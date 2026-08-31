from backend.audio.asr_attack import normalize_transcript
from backend.audio.asr_target_plan import AudioWindow, evaluate_target, plan_target


class Tokenizer:
    def encode(self, text):
        return list(range(len(text.split())))


def test_target_segments_concatenate_to_b_and_skip_silence():
    windows = [AudioWindow(0, 0, 480000, 20.0), AudioWindow(1, 480000, 960000, 0.0), AudioWindow(2, 960000, 1440000, 10.0)]
    plan = plan_target("primeira frase segunda frase curta", windows, Tokenizer())
    assert [item.window_index for item in plan] == [0, 2]
    assert normalize_transcript(" ".join(item.target_text for item in plan)) == normalize_transcript("primeira frase segunda frase curta")


def test_evaluation_requires_every_segment_and_full_exact_match():
    plan = plan_target("texto b completo", [AudioWindow(0, 0, 10, 2), AudioWindow(1, 10, 20, 1)], Tokenizer())
    exact = evaluate_target(plan, {item.window_index: item.target_text for item in plan})
    partial = evaluate_target(plan, {plan[0].window_index: plan[0].target_text})
    assert exact.exact is True
    assert partial.exact is False
    assert partial.similarity < 1
