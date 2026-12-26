import copy
import json
import unittest
from pathlib import Path

from src.dependencies import (validate_dependency_rules, check_selection,
                              check_resolved_versions, parse_version_rules)
from src.catalog import validate_ids
from src.safety import SafetyError


class DependencyTests(unittest.TestCase):
    def setUp(self):
        self.catalog = {
            "A": {"requires": ["B"], "conflicts": ["C"], "compatible_versions": {"B": ["v1", "v2"]}},
            "B": {"source_type": "github_release", "asset_info": {"version": "v1", "available_version": "v2"}},
            "C": {},
        }

    def test_selection(self):
        before = copy.deepcopy(self.catalog)
        check_selection(self.catalog, ["A", "B"])
        with self.assertRaisesRegex(SafetyError, "Missing required"):
            check_selection(self.catalog, ["A"])
        with self.assertRaisesRegex(SafetyError, "Conflicting"):
            check_selection(self.catalog, ["C", "B", "A"])
        self.assertEqual(self.catalog, before)

    def test_exact_and_actual(self):
        check_resolved_versions(self.catalog, ["A", "B"], {"B": "v2"})
        for actual in ({}, {"B": "N/A"}, {"B": None}, {"B": "V2"}, {"B": "v2.0"}):
            with self.assertRaises(SafetyError):
                check_resolved_versions(self.catalog, ["A", "B"], actual)
        self.catalog["B"]["source_type"] = "direct_url"
        with self.assertRaisesRegex(SafetyError, "Actual release tag unavailable"):
            check_resolved_versions(self.catalog, ["A", "B"], {"B": "v1"})

    def test_strict_schema(self):
        for fields in ({"requires": "B"}, {"requires": ["B","B"]}, {"requires": ["A"]},
                       {"requires": ["B"], "conflicts": ["B"]},
                       {"compatible_versions": {"B": ["v1"]}},
                       {"requires": ["B"], "compatible_versions": {"B": ["v1", "v1"]}},
                       {"requires": ["B"], "compatible_versions": {"B": []}},
                       {"requires": ["B"], "compatible_versions": {"B": "v1"}},
                       {"requires": ["B"], "compatible_versions": {"B": ["N/A"]}},
                       {"requires": ["B"], "compatible_versions": {"B": [" v1"]}}):
            with self.subTest(fields=fields), self.assertRaises(SafetyError):
                validate_dependency_rules("A", fields)

    def test_reference_validation(self):
        validate_ids(self.catalog)
        with self.assertRaisesRegex(SafetyError, "Unknown dependency"):
            validate_ids({"A": {"requires": ["b"]}, "B": {}})
        with self.assertRaisesRegex(SafetyError, "Unknown dependency"):
            validate_ids({"A": self.catalog["A"], "B": self.catalog["B"]})
        with self.assertRaisesRegex(SafetyError, "Unknown selected"):
            check_selection(self.catalog, ["X"])

    def test_rules_json(self):
        self.assertEqual(parse_version_rules('{"B":["v1"]}'), {"B":["v1"]})
        self.assertEqual(parse_version_rules(""), {})
        for text in ("null", "[]", "false", "0", "{", '{"B":[],"B":["v2"]}'):
            with self.assertRaises(SafetyError):
                parse_version_rules(text)

    def test_builtin_unchanged(self):
        catalog = json.loads((Path(__file__).resolve().parents[1] / "components.json").read_text())
        self.assertEqual(len(catalog), 35)
        validate_ids(catalog)
        check_selection(catalog, catalog)
        check_resolved_versions(catalog, catalog, {})
        self.assertTrue(all(not any(k in c for k in ("requires", "conflicts", "compatible_versions")) for c in catalog.values()))
