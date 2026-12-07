import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from WarThunderExtractor import extract_topic


class OutputFolderTests(unittest.TestCase):
    def extract_with_title(self, output_parent, title):
        response = Mock()
        response.json.return_value = {
            "title": title,
            "post_stream": {
                "posts": [{"post_number": 1, "cooked": "<p>Example post</p>"}]
            },
        }
        session = Mock()
        session.headers = {}
        session.get.return_value = response

        with patch("WarThunderExtractor.requests.Session", return_value=session):
            return extract_topic(
                "https://forum.warthunder.com/t/example/123",
                output_parent,
                download_images_enabled=False,
            )

    def test_extracts_into_sanitized_title_folder(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            output_parent = Path(temp_dir)

            output_folder = self.extract_with_title(
                output_parent, "Example: Topic/Name?"
            )

            self.assertEqual(output_folder.name, "Example_ Topic_Name_")
            self.assertEqual((output_folder / "title.txt").read_text(), "Example: Topic/Name?")
            self.assertTrue((output_folder / "post.txt").is_file())
            self.assertTrue((output_folder / "post_debug.html").is_file())

    def test_repeated_title_creates_a_new_numbered_folder(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            output_parent = Path(temp_dir)

            first_folder = self.extract_with_title(output_parent, "Example Topic")
            second_folder = self.extract_with_title(output_parent, "Example Topic")

            self.assertEqual(first_folder.name, "Example Topic")
            self.assertEqual(second_folder.name, "Example Topic (2)")


if __name__ == "__main__":
    unittest.main()
