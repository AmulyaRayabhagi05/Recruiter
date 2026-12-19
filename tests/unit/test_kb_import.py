import pytest

from app.core.errors import InputValidationError
from app.models.skill import Skill, SkillKind, SkillSource
from app.services.kb_core import core_skills, find_skills, load_core, tags_for
from app.services.kb_import import OnetTool, build_kb, parse_onet

CORE = {
    "domain": "tech",
    "categories": {"cloud": "Cloud", "database": "Databases"},
    "skills": {
        "aws": {"name": "AWS", "aliases": ["amazon web services aws"], "parents": ["cloud"]}
    },
    "onet": {
        "category_parents": {"2.E.6.d": ["database"]},
        "name_prefix_parents": {"Amazon ": "aws"},
        "exclude_categories": ["2.E.3.a"],
    },
}
GROUPS = {
    "2.E.6": "Data management software",
    "2.E.6.d": "Database management system software",
    "2.E.3": "Games",
    "2.E.3.a": "Action games",
}


def _by_id(skills: list[Skill]) -> dict[str, Skill]:
    return {s.id: s for s in skills}


def test_onet_tools_get_groups_mapped_categories_and_vendor_parent() -> None:
    tools = [OnetTool("Amazon DynamoDB", "2.E.6.d"), OnetTool("Doom", "2.E.3.a")]
    build = build_kb(CORE, GROUPS, tools)
    skills = _by_id(build.skills)
    dynamo = skills["amazon-dynamodb"]
    assert dynamo.parents == ["database-management-system-software", "aws"]
    assert dynamo.categories == ["database", "cloud"]
    assert dynamo.kind is SkillKind.SKILL and dynamo.source is SkillSource.ONET
    assert skills["data-management-software"].kind is SkillKind.GROUP
    assert "doom" not in skills  # excluded category


def test_onet_entry_merges_into_curated_without_changing_its_parents() -> None:
    build = build_kb(CORE, GROUPS, [OnetTool("Amazon Web Services AWS software", "2.E.6.d")])
    aws = _by_id(build.skills)["aws"]
    assert aws.parents == ["cloud"]  # curated hierarchy wins
    assert "amazon web services aws software" in aws.aliases


def test_tool_named_like_a_category_is_reported_not_merged() -> None:
    build = build_kb(CORE, GROUPS, [OnetTool("Databases", "2.E.6.d")])
    assert _by_id(build.skills)["database"].parents == []
    assert any("Databases" in c for c in build.conflicts)


def test_learned_skills_survive_an_import() -> None:
    learned = Skill(id="supabase", name="Supabase", parents=["database"], source=SkillSource.AUTO)
    supabase = _by_id(build_kb(CORE, learned=[learned]).skills)["supabase"]
    assert supabase.source is SkillSource.AUTO and supabase.ancestors == ["database"]


def test_cycle_in_curated_data_fails_the_import() -> None:
    bad = {
        **CORE,
        "skills": {"a": {"name": "A", "parents": ["b"]}, "b": {"name": "B", "parents": ["a"]}},
    }
    with pytest.raises(InputValidationError, match="cycle"):
        build_kb(bad)


def test_parse_onet_dedupes_tools_per_category() -> None:
    software = (
        "O*NET-SOC Code,Title,Workplace Example,Element ID,Element Name,Hot Technology,In Demand\n"
        "1,A,Python,2.E.7.e,OO dev,Y,N\n2,B,Python,2.E.7.e,OO dev,Y,N\n3,C, ,2.E.7.e,OO dev,N,N\n"
    )
    reference = "Element ID,Element Name,Description\n2.E.7.e,OO dev,x\n1.A,Other,x\n"
    groups, tools = parse_onet(software, reference)
    assert groups == {"2.E.7.e": "OO dev"}
    assert tools == [OnetTool("Python", "2.E.7.e")]


def test_curated_core_is_clean() -> None:
    build = build_kb(load_core())
    assert build.conflicts == []
    skills = core_skills()
    assert skills["aws-ec2"].ancestors == ["aws", "cloud"]
    assert skills["kubernetes"].categories == ["devops", "cloud"]
    assert "cplusplus" in skills["cplusplus"].aliases  # ids are terms too


def test_find_skills_in_free_text() -> None:
    assert find_skills("K8s, Golang, CI/CD, Node.JS, .NET and C or R") == [
        "kubernetes",
        "go",
        "ci-cd",
        "nodejs",
        "dotnet",
    ]


def test_tags_for_core_skills() -> None:
    assert tags_for(["aws-s3", "kubernetes", "unknown"]) == (
        ["aws", "cloud", "devops"],
        ["cloud", "devops"],
    )
