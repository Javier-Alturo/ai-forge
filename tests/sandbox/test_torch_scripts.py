"""PyTorch is allowed only for training scripts, and without its file access."""

from __future__ import annotations

import pytest

from core.sandbox.ast_validator import ASTValidator

TRAINING = """
import torch
import torch.nn as nn
from torch.utils.data import DataLoader, TensorDataset
torch.manual_seed(42)
x = torch.randn(64, 4)
model = nn.Linear(4, 1)
optimizer = torch.optim.SGD(model.parameters(), lr=0.1)
for (batch,) in DataLoader(TensorDataset(x), batch_size=16):
    optimizer.zero_grad()
    loss = model(batch).pow(2).mean()
    loss.backward()
    optimizer.step()
print("METRICS", loss.item() >= 0)
"""


def test_training_script_is_valid_only_with_torch_allowed():
    assert ASTValidator(allow_torch=True).validate(TRAINING).is_safe
    assert not ASTValidator().validate(TRAINING).is_safe


@pytest.mark.parametrize("code", [
    "import torch\ntorch.save({}, '/tmp/x')",
    "import torch\nt = torch\nt.load('/tmp/x')",
    "from torch import save",
    "from torch import *",
    "import torch.jit",
    "from torch.serialization import save",
    "import torch.nn.functional as F\nF.torch.save({}, '/tmp/x')",
    "import torch\ngetattr(torch, 'sa' + 've')({}, '/tmp/x')",
    "import torch\ntorch.__dict__['save']({}, '/tmp/x')",
    "import torch\ntorch.UntypedStorage.from_file('/tmp/x', True, 10)",
    "import subprocess",
])
def test_file_access_through_torch_is_refused(code):
    assert not ASTValidator(allow_torch=True).validate(code).is_safe


def test_training_script_runs():
    pytest.importorskip("torch")
    from agents.python_runner import run_python_code

    assert "METRICS True" in run_python_code(TRAINING, timeout_sec=100, allow_torch=True)
