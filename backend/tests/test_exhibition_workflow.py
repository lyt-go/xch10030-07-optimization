"""展览布展工作流回归测试：只依赖标准库，直接跑服务层。

运行：cd backend && .venv/bin/python -m unittest discover -s tests -v
每次测试用独立的临时 SQLite，不会碰运行期数据。
"""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock


class WorkflowTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {
            "WORKBENCH_DB": str(Path(self.tmpdir.name) / "workbench.sqlite3"),
        })
        self.env.start()
        # app.store 在导入时就读取了环境变量，所以每次都要重新构造。
        import importlib

        import app.store
        import app.seed
        import app.services.exhibition_workflow as flow

        importlib.reload(app.store)
        importlib.reload(app.seed)
        importlib.reload(flow)
        self.store = app.store.store
        self.flow = flow

    def tearDown(self) -> None:
        self.env.stop()
        self.tmpdir.cleanup()

    def edit_all(self):
        return self.store.edit_many([
            self.flow.ITEM_MODULE, self.flow.GUIDE_MODULE,
            self.flow.RECEIPT_MODULE, self.flow.CREDENTIAL_MODULE,
            self.flow.ENDORSEMENT_MODULE, self.flow.POLICY_MODULE,
        ])

    def test_seed_receipt_is_roster_but_fragment_is_not(self):
        roster = self.flow.roster("商周青铜器精品展")
        self.assertEqual(roster["count"], 1)
        self.assertEqual(roster["items"][0]["回执编号"], "BZ-2026-0001")

    def test_fragment_receipt_needs_signback_first(self):
        with self.edit_all():
            with self.assertRaises(self.flow.WorkflowError):
                self.flow.issue_receipt({"藏品编号": "ARTI-0006",
                                         "展览名称": "商周青铜器精品展"})

    def test_endorsement_and_signback_commit_together(self):
        with self.edit_all():
            result = self.flow.submit_endorsement_with_signback({
                "批单号": "PD-2026-0001",
                "来源回执": "BZ-2026-0001",
                "明细": [
                    {"藏品编号": "ARTI-0001", "新保险金额": 3600000,
                     "新保险期限": "2026-07-15至2027-01-15"},
                    {"藏品编号": "ARTI-0006", "新保险金额": 800000,
                     "新保险期限": "2026-07-15至2027-01-15"},
                ],
                "引导单号": "YD-2026-0002",
                "签收结果": "相符",
            })
            self.assertTrue(result["atomic"])
            self.assertEqual(result["guide"]["status"], "已签回")
            self.assertTrue(result["credential"]["可签发回执"])
            # 鼎的已签发回执是快照，批改后金额与保单编号仍保持签发时值。
            receipt = self.flow.find_receipt(receipt_code="BZ-2026-0001")
            self.assertEqual(receipt["保险金额"], 3000000.0)
            self.assertEqual(receipt["保单编号"], 3)
            self.assertEqual(receipt["原展位"], "A展厅一层·中央展台")
            baseline = self.store.rows(self.flow.ENDORSEMENT_MODULE)[0]["批改前回执承保"]
            self.assertEqual(baseline["承保明细"], receipt["承保明细"])

    def test_signback_failure_rolls_back_endorsement(self):
        policy_before = self.store.find(self.flow.POLICY_MODULE, 3)["保险金额"]
        with self.assertRaises(self.flow.WorkflowError):
            with self.edit_all():
                self.flow.submit_endorsement_with_signback({
                    "批单号": "PD-ROLLBACK",
                    "明细": [{"藏品编号": "ARTI-0001", "新保险金额": 9999999}],
                    "引导单号": "YD-2026-0002",
                    "签收结果": "坏值",
                })
        self.assertEqual(self.store.find(self.flow.POLICY_MODULE, 3)["保险金额"], policy_before)
        self.assertFalse(any(row["批单号"] == "PD-ROLLBACK"
                             for row in self.store.rows(self.flow.ENDORSEMENT_MODULE)))

    def test_old_guide_still_resolves_after_signback(self):
        with self.edit_all():
            guide = self.flow.find_guide(guide_code="YD-2026-0002")
            self.flow.signback_guide(guide, {"签收结果": "相符"})
        detail = self.flow.guide_detail(self.flow.find_guide(guide_code="YD-2026-0002"))
        self.assertEqual(detail["status"], "已签回")
        self.assertTrue(detail["签收相符"])
        self.assertIsNotNone(detail["布展凭据"])
        self.assertTrue(detail["当前承保"]["承保有效"])

    def test_invalid_period_item_cannot_enter_roster(self):
        with self.edit_all():
            self.flow.apply_endorsement({"藏品编号": "ARTI-0002", "险期无效": True})
            item = self.flow.create_item({"展览名称": "商周青铜器精品展",
                                          "藏品编号": "ARTI-0002", "藏品名称": "青花瓷瓶",
                                          "展位": "A展厅一层·东侧展柜"})
            self.flow.register_arrival(item)
            with self.assertRaises(self.flow.WorkflowError):
                self.flow.issue_receipt({"藏品编号": "ARTI-0002",
                                         "展览名称": "商周青铜器精品展"})
        # 名单里仍然只有种子数据里的青铜鼎，青花瓷瓶没有进入。
        self.assertEqual(self.flow.roster("商周青铜器精品展")["count"], 1)

    def test_coverage_audit_matches_receipt_and_endorsement(self):
        with self.edit_all():
            self.flow.apply_endorsement({
                "批单号": "PD-2026-0001",
                "来源回执": "BZ-2026-0001",
                "明细": [{"藏品编号": "ARTI-0001", "新保险金额": 3600000}],
            })
        audit = self.flow.coverage_audit(exhibit_name="商周青铜器精品展")
        ding = next(row for row in audit["items"] if row["藏品编号"] == "ARTI-0001")
        self.assertTrue(ding["历史回执仍可调阅"])
        correlation = ding["回执批单核对"][0]
        self.assertTrue(correlation["快照一致"])
        self.assertEqual(correlation["签发时保单编号"], 3)


if __name__ == "__main__":
    unittest.main()
