"""Optional local encoder. No network access, plugins or downloaded Python code."""
import hashlib
from pathlib import Path

REVISION = "75c43b069aac4d136ba6bc1122f995fedcfd2781"
FILES = {
    "tokenizer.json": "48cea5d44424912a6fd1ea647bf4fe50b55ab8b1e5879c3275f80e339e8fae26",
    "model_quantized.onnx": "15b717c382bcb518ba457b93ea6850ede7f4f1cd8937454aa06972366cd19bcc",
}

# Values describe a decision to consider, not an identity assigned to a person.
TOPICS = {
    "share": ("项目可考虑开放源码与分享", ["我想把作品开源分享给别人", "做完后我希望其他人也能自由使用和改进"]),
    "continuity": ("长期使用时重视记忆连续性", ["我更在意长期记忆效果，希望新会话能接得上", "希望用久了也能记得之前的事"]),
    "restraint": ("探索时需要限制无关发散", ["不要过度联想和发散", "希望有规则避免想太多，控制思考范围"]),
    "privacy": ("优先考虑本地数据控制", ["我希望数据只留在自己电脑上", "我在意隐私和个人信息由我掌控"]),
    "creativity": ("愿意尝试新的创作方向", ["我想探索新的创作可能性", "希望用创作表达自己的经历和灵感"]),
    "examples": ("解释时可优先给实例", ["我更喜欢用具体例子理解一个概念", "要是你能举个实际的例子我就好理解了"]),
    "validation": ("重视可验证的结果", ["希望做完亲自验证效果", "我想看到实际运行的证据和验证结果"]),
    "speed": ("关注响应速度", ["希望减少等待时间响应更快", "我更在乎速度和延迟"]),
}


def verified(folder, name):
    b = (Path(folder) / name).read_bytes()
    if hashlib.sha256(b).hexdigest() != FILES[name]:
        raise ValueError("unexpected model artifact")
    return b


class Encoder:
    def __init__(self, folder):
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer
        self.np = np
        self.tok = Tokenizer.from_str(verified(folder, "tokenizer.json").decode("utf-8"))
        self.tok.enable_truncation(max_length=192)
        self.tok.enable_padding()
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 2
        opts.inter_op_num_threads = 1
        self.session = ort.InferenceSession(verified(folder, "model_quantized.onnx"),
                                            opts, providers=["CPUExecutionProvider"])
        self.labels = [k for k, (_, samples) in TOPICS.items() for _ in samples]
        self.index = self.embed([s for _, samples in TOPICS.values() for s in samples])

    def embed(self, strings):
        enc = self.tok.encode_batch(strings)
        inputs = {name: self.np.array([getattr(x, attr) for x in enc], dtype="int64")
                  for name, attr in [("input_ids", "ids"), ("attention_mask", "attention_mask"),
                                     ("token_type_ids", "type_ids")]}
        v = self.session.run(None, inputs)[0][:, 0, :]
        return v / self.np.maximum(self.np.linalg.norm(v, axis=1, keepdims=True), 1e-10)

    def rank(self, text):
        scores = self.index @ self.embed([text])[0]
        best = {k: max(float(s) for tag, s in zip(self.labels, scores) if tag == k) for k in TOPICS}
        return sorted(best.items(), key=lambda x: -x[1])

    def match(self, text):
        (label, score), (_, runner_up) = self.rank(text)[:2]
        if score >= 0.73 and score - runner_up >= 0.055:
            return label
        return None
