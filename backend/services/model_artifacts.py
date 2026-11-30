from hashlib import file_digest


def model_version(path):
    with open(path, "rb") as weights:
        return "model-v1+" + file_digest(weights, "sha256").hexdigest()[:12]
