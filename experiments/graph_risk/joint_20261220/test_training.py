"""Run on CPU from this directory with python test_training.py."""
import unittest
from types import SimpleNamespace

import torch
from torch.nn import functional as F

from scorer import backward, shared_layout
from train import expand


class TrainingTests(unittest.TestCase):
    def test_isolated_suffixes(self):
        sequences = expand([1, 2], [3, 4, 5, 6], [2, 2])
        tokens, positions, ends, (prefix, masks) = shared_layout(sequences, 0, device="cpu")
        self.assertEqual(tokens.tolist(), [[1, 2, 3, 4, 5, 6]])
        self.assertEqual(positions.tolist(), [[0, 1, 2, 3, 2, 3]])
        self.assertEqual(ends.tolist(), [3, 5])
        self.assertEqual(prefix, 2)
        mask = torch.cat([bias[0, 0] for _, bias in masks])
        self.assertEqual(torch.isfinite(mask).int().tolist(), [
            [1, 1, 1, 0, 0, 0], [1, 1, 1, 1, 0, 0],
            [1, 1, 0, 0, 1, 0], [1, 1, 0, 0, 1, 1],
        ])

    def test_weighted_gradients(self):
        for labels, weights in [([1], [1.0]), ([0, 1, 0], [0.25, 0.5, 0.25])]:
            logits = torch.arange(len(labels), dtype=torch.float32, requires_grad=True)
            model = SimpleNamespace(devices=["cpu"], decision_logits=lambda _: (
                (slice(i, i+1), logits[i:i+1]) for i in range(len(labels))
            ))
            target = torch.tensor(labels).float()
            expected = F.binary_cross_entropy_with_logits(logits, target, reduction="none")
            reference, = torch.autograd.grad((expected * torch.tensor(weights)).sum() / 5, logits)
            backward(model, None, labels, torch.amp.GradScaler("cpu", enabled=False), divisor=5)
            torch.testing.assert_close(logits.grad, reference)


if __name__ == "__main__":
    unittest.main()
