from unittest.mock import MagicMock, patch

from utils import reranker


def test_scoring_runs_off_the_event_loop():
    """predict() takes about 0.3 s, and every other request of the web worker waited for it."""
    model = MagicMock(predict=MagicMock(return_value=[0.5]))
    ran = []
    with patch.object(reranker, '_get_model', return_value=model), \
         patch.object(reranker, 'run_cpu_bound', side_effect=lambda fn, *a: (ran.append(fn), fn(*a))[1]):
        assert reranker.rerank_passages('q', ['p']) == [0.5]
    assert ran == [reranker._score]
