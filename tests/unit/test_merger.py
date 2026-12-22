"""Unit tests for streaming contact merge."""

from br_contact_formatter.domain.merger import merge_summaries
from br_contact_formatter.domain.models import DiscardedRow, ProcessingSummary


def test_merge_separates_new_and_fills_missing_names() -> None:
    contacted = ProcessingSummary(
        total=2,
        duplicates=0,
        valid={
            "+5511900001001": "",
            "+5531900001003": "Carla Exemplo",
        },
        landlines=[DiscardedRow("Fixo 1", "3432345678", "telefone fixo")],
    )
    primary = ProcessingSummary(
        total=4,
        duplicates=1,
        valid={
            "+5511900001001": "Alice Exemplo",
            "+5511900001002": "Carlos",
        },
        invalid=[DiscardedRow("", "999999999999999", "tamanho fora do padrão")],
    )

    result = merge_summaries(contacted, primary)

    assert result.new_count == 1
    assert result.already_contacted_count == 1
    assert result.merged_count == 3
    assert result.total_duplicates == 1
    assert list(result.iter_new()) == [("+5511900001002", "Carlos")]
    assert list(result.iter_already_contacted()) == [("+5511900001001", "Alice Exemplo")]
    assert list(result.iter_merged()) == [
        ("+5511900001001", "Alice Exemplo"),
        ("+5531900001003", "Carla Exemplo"),
        ("+5511900001002", "Carlos"),
    ]
    assert len(list(result.iter_landlines())) == 1
    assert len(list(result.iter_invalid())) == 1
