# Run in the pinned inference environment before putting a cover on the queue.
import sys, json
from acemusic.options import validate_options
from acemusic.lm.stages import completed_abc_prefix

score, semitones, octaves = json.load(sys.stdin)
try:
    if completed_abc_prefix(score + '\n') != score:
        raise ValueError('Include a K: key line and finish the score with a complete bar (|).')
    validate_options(dict(caption='Cover', lyrics='[Instrumental]', duration=30,
                          score=score, score_semitones=semitones, score_octaves=octaves))
except (ValueError, ArithmeticError, AssertionError, IndexError) as exc:
    print(str(exc) or 'Invalid score')
    sys.exit(1)
