"""Fresh-base operation reward classifier; high score means oracle agreement."""
import json
from pathlib import Path

from cs769.models.risk_model import build, encode, load_tokenizer, tensor_input


class OperationRewardModel:
    def __init__(self, config, checkpoint=None):
        import random
        import torch
        self.torch = torch
        torch.set_num_threads(4)
        random.seed(config['seed'])
        torch.manual_seed(config['seed'])
        torch.cuda.manual_seed_all(config['seed'])
        self.config = config
        self.tokenizer = load_tokenizer(config['model_path'])
        self.model = build(config, self.tokenizer)
        if checkpoint is not None:
            state = torch.load(checkpoint, map_location='cpu', weights_only=True)
            names = {k for k, p in self.model.named_parameters() if p.requires_grad}
            if set(state) != names:
                raise ValueError('Checkpoint does not match operation reward model')
            with torch.no_grad():
                for name, parameter in self.model.named_parameters():
                    if parameter.requires_grad:
                        parameter.copy_(state[name].to(parameter.device))
        self.inference_tokens = 0
        self.calls = 0

    def ids(self, text):
        return encode([{'id': 'information+operation', 'text': text}], self.tokenizer, self.config['max_length'])[0]

    def logit(self, ids):
        with self.torch.autocast('cuda', dtype=self.torch.float16):
            return self.model(**tensor_input(ids)).logits.float().reshape(())

    def score(self, texts):
        self.model.eval()
        values = []
        for text in texts:
            ids = self.ids(text)
            with self.torch.no_grad():
                values.append(float(self.torch.sigmoid(self.logit(ids))))
            self.calls += 1
            self.inference_tokens += len(ids)
        return values

    def save(self, path):
        path = Path(path)
        if path.exists():
            raise FileExistsError('Do not overwrite checkpoint')
        path.parent.mkdir(parents=True, exist_ok=True)
        self.torch.save({k: p.detach().cpu().clone() for k, p in self.model.named_parameters() if p.requires_grad}, path)
