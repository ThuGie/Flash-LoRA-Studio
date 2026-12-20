"""Run the pinned staged LM without loading the Flash decoder."""
import json
from pathlib import Path

def install_codes_only(generate, options):
    class CodesOnly(generate.Pipeline):
        def take_stage(self, stage):
            if stage == 'audio':
                self.stop('lm')
                return
            return super().take_stage(stage)

        def render_ready(self, session, closed, **kwargs):
            return None

    def write_codes(args):
        generate.configure('cli')
        root = args.out.resolve()
        root.mkdir(exist_ok=True, parents=True)
        session = generate.Session(root, options)
        pipeline = CodesOnly(generate.worker_commands(args), session.directory/'logs',
                             staged=True, quiet=args.quiet)
        try:
            pipeline.run(session)
        finally:
            pipeline.close()
        if session.status != 'complete' or not session.state.get('music_tokens'):
            raise RuntimeError('No completed music codes. Check the LM session log.')
        print('Saved', len(session.state['music_tokens']), 'music codes', flush=True)
        write_codes.directory = session.directory

    generate.generate = write_codes
    return write_codes


def restore_codes(generate, source, options):
    import numpy as np
    # Copy only the LM state. Each render starts with an empty audio timeline.
    with np.load(Path(source).parent/'state.npz', allow_pickle=False) as data:
        state = json.loads(data['metadata'].item())['state']
    if not state.get('lm_complete') or not state.get('music_tokens'):
        raise ValueError('This session has no complete LM result')
    new_session = generate.Session
    def from_codes(root, ignored):
        session = new_session(root, options)
        session.state = state
        return session
    generate.Session = from_codes
