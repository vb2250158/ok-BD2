import scripts.verify_level30_static_flow as verifier


def test_detail_verifier_ignores_disabled_non_placeholder_nodes():
    flow = {
        "nodes": [
            {
                "uid": "optional-preflight",
                "enabled": False,
                "visual": {"placeholder": False},
            },
            {
                "uid": "level-1",
                "visual": {"level": 1},
            },
        ]
    }
    issues = []

    verifier.validate_detail_flow({verifier.DETAIL_FLOW: flow}, issues)

    assert not any(issue["code"] == "disabled-detail-placeholders" for issue in issues)


def test_detail_verifier_reports_disabled_placeholder_nodes():
    flow = {
        "nodes": [
            {
                "uid": "missing-production",
                "name": "占位：缺生产模板",
                "enabled": False,
                "visual": {
                    "level": 1,
                    "taskEventId": "EProduction_Bread_1",
                    "placeholder": True,
                    "missing": "缺少真实生产流程模板",
                },
            },
        ]
    }
    issues = []

    verifier.validate_detail_flow({verifier.DETAIL_FLOW: flow}, issues)

    placeholder_issues = [issue for issue in issues if issue["code"] == "disabled-detail-placeholders"]
    assert len(placeholder_issues) == 1
    assert placeholder_issues[0]["extra"]["nodes"][0]["uid"] == "missing-production"


def test_issue_detail_lines_include_missing_node_context():
    lines = verifier.issue_detail_lines({
        "extra": {
            "nodes": [
                {
                    "uid": "missing-production",
                    "name": "占位：缺生产模板",
                    "level": 2,
                    "taskEventId": "EProduction_Bread_1",
                    "missing": "缺少真实生产流程模板",
                }
            ]
        }
    })

    assert lines == [
        "  - 节点清单：",
        "    - L2 `EProduction_Bread_1` `missing-production` 占位：缺生产模板：缺少真实生产流程模板",
    ]
