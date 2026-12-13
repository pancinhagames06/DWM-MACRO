import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
os.environ["DMO_NO_SESSION"] = "1"   # testes não criam nem apagam sessões de registro na pasta logs/

from dmo_macro.clock import SimClock  # noqa: E402
from dmo_macro.config import load_config  # noqa: E402
from dmo_macro.farm import FarmBot  # noqa: E402
from dmo_macro.input_backend import RecordingInput  # noqa: E402
from dmo_macro.logging_setup import setup_logging  # noqa: E402
from dmo_macro.sim.game import SimConfig, SimGame  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _logs(tmp_path_factory):
    setup_logging("INFO", tmp_path_factory.mktemp("logs"), console=False, file_prefix="teste")


@pytest.fixture
def cfg():
    # Sempre os PADRÕES do código: o config.yaml da pasta é o do usuário (tempos, modo de combate...)
    # e mudaria os números esperados pelos testes.
    from dmo_macro.config import default_config
    return default_config()


def make_env(cfg, **sim_kwargs):
    clock = SimClock()
    game = SimGame(cfg, SimConfig(**sim_kwargs), clock)
    inp = RecordingInput(sink=game.on_key)
    bot = FarmBot(cfg, game, inp, clock)
    return clock, game, inp, bot


def holds(game, keys=("W", "A", "S", "D")):
    """Lista (tecla, início, duração) de cada pressionamento de movimento."""
    out, down_at = [], {}
    for t, k, down in game.log_keys:
        if k not in keys:
            continue
        if down:
            down_at[k] = t
        elif k in down_at:
            start = down_at.pop(k)
            out.append((k, start, t - start))
    return out
