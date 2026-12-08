"""Pin syntactic calls and source ranges before introducing a resolver."""

import pytest

from app.parsing.parser import CallSite, get_parser


@pytest.mark.parametrize(
    ("path", "language", "source", "expected"),
    [
        (
            "sample.py",
            "Python",
            'def run():\n    helper(\n        client.fetch("é"),\n    )\n    # ignored()\n',
            (CallSite("helper", 2, 4), CallSite("client.fetch", 3, 3)),
        ),
        (
            "sample.ts",
            "TypeScript",
            'export const run = () => tools.fetch(\n  helper("é"),\n);\n',
            (CallSite("tools.fetch", 1, 3), CallSite("helper", 2, 2)),
        ),
        (
            "sample.tsx",
            "TypeScript",
            "const element = <div>{factory().render()}</div>;\n",
            (CallSite("factory", 1, 1), CallSite("factory().render", 1, 1)),
        ),
        (
            "sample.js",
            "JavaScript",
            'const fake = "not_a_call()";\nreal();\n',
            (CallSite("real", 2, 2),),
        ),
    ],
)
def test_records_calls_without_resolving_targets(path, language, source, expected):
    result = get_parser().parse(source, file_path=path, language=language)
    assert result.call_sites == expected


def test_retains_calls_when_unrelated_source_is_malformed():
    result = get_parser().parse("helper()\n?\n", file_path="broken.py", language="Python")
    assert result.had_errors
    assert result.call_sites == (CallSite("helper", 1, 1),)


def test_unsupported_sources_have_no_call_sites():
    result = get_parser().parse("helper()", file_path="sample.txt", language="Text")
    assert result.unsupported
    assert result.call_sites == ()
