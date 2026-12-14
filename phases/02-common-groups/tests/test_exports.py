import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common_groups.checkpoint import Checkpoint
from common_groups.exports import write_batch_outputs
from common_groups.input_loader import load_input_file


class ExportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.output = self.root / "output"

    def tearDown(self):
        self.temp.cleanup()

    def _checkpoint(self, input_path):
        source = load_input_file(input_path)
        checkpoint = Checkpoint.open(self.output / "checkpoint.json", source)
        for index, record in enumerate(checkpoint.payload["records"]):
            if record["status"] == "pending":
                checkpoint.update_record(index, status="rejected", reason_code="user_not_found",
                                         result=None, input_value=record["username"])
        return source, checkpoint

    def test_txt_exports_reason_report_and_retry_input(self):
        path = self.root / "users.txt"
        path.write_text("user_one\nuser_two\n", encoding="utf-8")
        source, checkpoint = self._checkpoint(path)
        outputs = write_batch_outputs(source, checkpoint, self.output)
        self.assertEqual(outputs["rejected_retry"].read_text(encoding="utf-8"), "user_one\nuser_two\n")
        with outputs["rejected_with_reasons"].open(encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["reason_code"], "user_not_found")

    def test_csv_retry_export_preserves_header_and_complete_rows(self):
        path = self.root / "users.csv"
        path.write_text("username,source\nuser_one,manual\nuser_two,import\n", encoding="utf-8")
        source, checkpoint = self._checkpoint(path)
        outputs = write_batch_outputs(source, checkpoint, self.output)
        with outputs["rejected_retry"].open(encoding="utf-8", newline="") as handle:
            rows = list(csv.reader(handle))
        self.assertEqual(rows, [["username", "source"], ["user_one", "manual"], ["user_two", "import"]])

    def test_result_json_contains_group_details(self):
        path = self.root / "users.txt"
        path.write_text("user_one\n", encoding="utf-8")
        source = load_input_file(path)
        checkpoint = Checkpoint.open(self.output / "checkpoint.json", source)
        checkpoint.update_record(0, status="success", result={"target": "@user_one", "count": 1,
            "groups": [{"group_id": 9, "title": "Group", "is_member": True}]})
        outputs = write_batch_outputs(source, checkpoint, self.output)
        payload = json.loads(outputs["results"].read_text(encoding="utf-8"))
        self.assertEqual(payload["results"][0]["result"]["groups"][0]["group_id"], 9)

    def test_rejected_and_failed_rows_are_both_exported_with_status(self):
        path = self.root / "users.txt"
        path.write_text("user_one\nuser_two\nuser_three\n", encoding="utf-8")
        source = load_input_file(path)
        checkpoint = Checkpoint.open(self.output / "checkpoint.json", source)
        checkpoint.update_record(0, status="rejected", reason_code="user_not_found")
        checkpoint.update_record(1, status="failed", reason_code="empty_user_lookup")
        checkpoint.update_record(2, status="success", result={"target": "@user_three", "count": 0, "groups": []})

        outputs = write_batch_outputs(source, checkpoint, self.output)

        self.assertEqual(outputs["rejected_retry"].read_text(encoding="utf-8"), "user_one\nuser_two\n")
        with outputs["rejected_with_reasons"].open(encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(
            [(row["row_number"], row["reason_code"], row["status"]) for row in rows],
            [("1", "user_not_found", "rejected"), ("2", "empty_user_lookup", "failed")],
        )
        self.assertEqual(rows[1]["reason"], "Bale returned no profile for this identifier.")

    def test_pending_rows_are_not_exported_as_unresolved(self):
        path = self.root / "users.txt"
        path.write_text("user_one\nuser_two\n", encoding="utf-8")
        source = load_input_file(path)
        checkpoint = Checkpoint.open(self.output / "checkpoint.json", source)
        checkpoint.update_record(0, status="failed", reason_code="rpc_timeout")

        outputs = write_batch_outputs(source, checkpoint, self.output)

        self.assertEqual(outputs["rejected_retry"].read_text(encoding="utf-8"), "user_one\n")
        with outputs["rejected_with_reasons"].open(encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual([row["row_number"] for row in rows], ["1"])

    def test_xlsx_retry_export_keeps_header_and_rejected_rows(self):
        from openpyxl import Workbook, load_workbook
        path = self.root / "users.xlsx"
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "Users"
        sheet.append(["username", "source"])
        sheet.append(["user_one", "manual"])
        sheet.append(["user_two", "import"])
        workbook.save(path)
        workbook.close()
        source, checkpoint = self._checkpoint(path)
        outputs = write_batch_outputs(source, checkpoint, self.output, sheet_name="Users")
        result = load_workbook(outputs["rejected_retry"], read_only=True, data_only=True)
        try:
            rows = list(result["Users"].values)
        finally:
            result.close()
        self.assertEqual(rows, [("username", "source"), ("user_one", "manual"), ("user_two", "import")])


if __name__ == "__main__":
    unittest.main()
