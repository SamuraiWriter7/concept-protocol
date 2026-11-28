#!/usr/bin/env python3
"""
Concept Protocol v0.1 Validator

Level 1: JSON Schema validation
Level 2: Concept integrity validation

Semantic validation and inference execution
are outside the scope of this validator.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError


ROOT_DIR = Path(__file__).resolve().parents[1]

SCHEMA_PATH = ROOT_DIR / "schemas" / "concept.schema.json"
EXAMPLES_DIR = ROOT_DIR / "examples"


def reject_duplicate_keys(pairs):
    """Reject duplicate keys in JSON objects."""

    result = {}

    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")

        result[key] = value

    return result


def reject_invalid_constant(value):
    """Reject non-standard JSON numeric constants."""

    raise ValueError(f"Invalid JSON constant: {value}")


def load_json(path: Path):
    """Load a UTF-8 JSON document."""

    with path.open("r", encoding="utf-8") as file:
        return json.load(
            file,
            object_pairs_hook=reject_duplicate_keys,
            parse_constant=reject_invalid_constant,
        )


def relative_path(path: Path) -> str:
    """Return a repository-relative path."""

    return path.relative_to(ROOT_DIR).as_posix()


def format_error_path(error) -> str:
    """Convert a schema validation path into a readable path."""

    result = "$"

    for part in error.absolute_path:
        if isinstance(part, int):
            result += f"[{part}]"
        else:
            result += f".{part}"

    return result


def validate_structure(
    concept,
    validator: Draft202012Validator,
) -> list[str]:
    """Level 1: Validate a Concept Object against JSON Schema."""

    errors = []

    validation_errors = sorted(
        validator.iter_errors(concept),
        key=lambda error: (
            format_error_path(error),
            error.message,
        ),
    )

    for error in validation_errors:
        location = format_error_path(error)

        errors.append(
            f"Schema error at {location}: {error.message}"
        )

    return errors


def find_duplicates(values) -> list:
    """Return values occurring more than once."""

    counts = Counter(values)

    return sorted(
        value
        for value, count in counts.items()
        if count > 1
    )


def validate_integrity(concept: dict) -> list[str]:
    """Level 2: Validate internal concept consistency."""

    errors = []

    concept_id = concept["concept_id"]

    # -------------------------------------------------
    # 1. Duplicate structural entities
    # -------------------------------------------------

    entities = concept["structure"]["entities"]

    for entity in find_duplicates(entities):
        errors.append(
            f"Duplicate entity name: {entity}"
        )

    # -------------------------------------------------
    # 2. Duplicate operation names
    # -------------------------------------------------

    operation_names = [
        operation["name"]
        for operation in concept["operations"]
    ]

    for name in find_duplicates(operation_names):
        errors.append(
            f"Duplicate operation name: {name}"
        )

    # -------------------------------------------------
    # 3. Duplicate metric names
    # -------------------------------------------------

    metric_names = [
        metric["name"]
        for metric in concept["metrics"]
    ]

    for name in find_duplicates(metric_names):
        errors.append(
            f"Duplicate metric name: {name}"
        )

    # -------------------------------------------------
    # 4. Duplicate relation pairs
    # -------------------------------------------------

    relation_pairs = [
        (relation["type"], relation["target"])
        for relation in concept["relations"]
    ]

    for relation_type, target in find_duplicates(
        relation_pairs
    ):
        errors.append(
            f"Duplicate relation: "
            f"{relation_type} -> {target}"
        )

    # -------------------------------------------------
    # 5. Self-referencing relations
    # -------------------------------------------------

    for relation in concept["relations"]:
        if relation["target"] == concept_id:
            errors.append(
                f"Self-referencing relation: "
                f"{concept_id} -> {concept_id}"
            )

    # -------------------------------------------------
    # 6. Provenance consistency
    # -------------------------------------------------

    provenance = concept["provenance"]

    if (
        provenance["source"] is None
        and provenance["verification"] != "unverified"
    ):
        errors.append(
            "Provenance error: a null source requires "
            "verification to be unverified."
        )

    return errors


def validate_collection(
    concepts: list[tuple[Path, dict]],
) -> dict[Path, list[str]]:
    """Validate concept identity across multiple files."""

    errors = {}
    identifiers = {}

    for path, concept in concepts:
        concept_id = concept["concept_id"]

        identifiers.setdefault(concept_id, []).append(path)

    for concept_id, paths in identifiers.items():
        if len(paths) > 1:
            locations = ", ".join(
                relative_path(path)
                for path in paths
            )

            for path in paths:
                errors.setdefault(path, []).append(
                    f"Duplicate concept identifier: "
                    f"{concept_id} ({locations})"
                )

    return errors


def collect_unresolved_relations(
    concepts: list[tuple[Path, dict]],
) -> list[tuple[Path, str, str]]:
    """
    Identify unresolved external concept references.

    Unresolved references are allowed in CP v0.1
    and do not cause validation failure.
    """

    registered_ids = {
        concept["concept_id"]
        for _, concept in concepts
    }

    unresolved = []

    for path, concept in concepts:
        for relation in concept["relations"]:
            target = relation["target"]

            if target not in registered_ids:
                unresolved.append(
                    (
                        path,
                        relation["type"],
                        target,
                    )
                )

    return unresolved


def main() -> int:
    """Run Concept Protocol validation."""

    print("=" * 60)
    print("Concept Protocol v0.1 Validator")
    print("=" * 60)

    # -------------------------------------------------
    # Load and validate the schema
    # -------------------------------------------------

    if not SCHEMA_PATH.is_file():
        print("[FAIL] Concept schema not found.")
        print(f"Expected: {relative_path(SCHEMA_PATH)}")
        return 1

    try:
        schema = load_json(SCHEMA_PATH)

        Draft202012Validator.check_schema(schema)

        validator = Draft202012Validator(schema)

    except (
        OSError,
        ValueError,
        SchemaError,
    ) as error:
        print(f"[FAIL] Invalid schema: {error}")
        return 1

    print("[PASS] JSON Schema is valid.")

    # -------------------------------------------------
    # Discover example files
    # -------------------------------------------------

    if not EXAMPLES_DIR.is_dir():
        print("[FAIL] Examples directory not found.")
        return 1

    example_files = sorted(
        EXAMPLES_DIR.glob("*.json")
    )

    if not example_files:
        print("[FAIL] No Concept Objects found.")
        return 1

    print(
        f"[INFO] Discovered {len(example_files)} "
        "Concept Object file(s)."
    )

    print("-" * 60)

    concepts = []

    file_errors = {
        path: []
        for path in example_files
    }

    # -------------------------------------------------
    # Validate individual Concept Objects
    # -------------------------------------------------

    for path in example_files:

        try:
            concept = load_json(path)

        except (OSError, ValueError) as error:
            file_errors[path].append(
                f"JSON loading error: {error}"
            )
            continue

        structural_errors = validate_structure(
            concept,
            validator,
        )

        if structural_errors:
            file_errors[path].extend(
                structural_errors
            )
            continue

        integrity_errors = validate_integrity(
            concept
        )

        file_errors[path].extend(
            integrity_errors
        )

        concepts.append(
            (path, concept)
        )

    # -------------------------------------------------
    # Validate the concept collection
    # -------------------------------------------------

    collection_errors = validate_collection(
        concepts
    )

    for path, errors in collection_errors.items():
        file_errors[path].extend(errors)

    # -------------------------------------------------
    # Report validation results
    # -------------------------------------------------

    passed = 0
    failed = 0

    for path in example_files:

        errors = file_errors[path]
        location = relative_path(path)

        if errors:
            failed += 1

            print(f"[FAIL] {location}")

            for error in errors:
                print(f"  - {error}")

        else:
            passed += 1

            print(f"[PASS] {location}")

    # -------------------------------------------------
    # Report unresolved external references
    # -------------------------------------------------

    unresolved = collect_unresolved_relations(
        concepts
    )

    if unresolved:
        print("-" * 60)

        print(
            "[INFO] Unresolved concept references "
            "(allowed in v0.1):"
        )

        for path, relation_type, target in unresolved:
            print(
                f"  {relative_path(path)}: "
                f"{relation_type} -> {target}"
            )

    # -------------------------------------------------
    # Validation summary
    # -------------------------------------------------

    print("=" * 60)
    print("Validation Summary")
    print("=" * 60)

    print(f"Concept files:          {len(example_files)}")
    print(f"Passed:                 {passed}")
    print(f"Failed:                 {failed}")
    print(f"Unresolved references:  {len(unresolved)}")
    print("Semantic validation:    NOT PERFORMED")
    print("Inference execution:    DISABLED")

    print("-" * 60)

    if failed > 0:
        print("RESULT: FAIL")
        return 1

    print("RESULT: PASS")

    return 0


if __name__ == "__main__":
    sys.exit(main())
