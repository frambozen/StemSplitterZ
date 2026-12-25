"""Reading a PyTorch checkpoint's weights as NumPy arrays, without PyTorch.

A checkpoint is a zip of raw arrays and a pickle that says how to rebuild them.
Unpickling normally runs whatever the file names; this reader allows only the few
names that describe arrays and dictionaries, and refuses anything else, so a file
cannot run code here.
"""
import collections
import pickle
import zipfile

import numpy as np

_KINDS = {
    "FloatStorage": np.float32, "HalfStorage": np.float16, "DoubleStorage": np.float64,
    "BFloat16Storage": "bfloat16", "LongStorage": np.int64, "IntStorage": np.int32,
    "ShortStorage": np.int16, "CharStorage": np.int8, "ByteStorage": np.uint8, "BoolStorage": np.bool_,
}


class _Kind(str):
    """The name of a storage type, standing in for the class pickle asks for."""


def _rebuild(storage, offset, size, stride, *_):
    if not size:
        return storage[offset:offset + 1].reshape(()).copy()
    item = storage.itemsize
    return np.lib.stride_tricks.as_strided(storage[offset:], tuple(size), tuple(s * item for s in stride)).copy()


def _parameter(data, *_):
    return data


def load(path) -> dict:
    """The checkpoint's weights, {name: array}. Unwraps {"state_dict": ...} if that is how it was saved."""
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        index = next(n for n in names if n.endswith("data.pkl"))
        root = index[: -len("data.pkl")]
        if (root + "byteorder") in names and archive.read(root + "byteorder").strip() not in (b"little", b""):
            raise ValueError("big-endian checkpoint")
        loaded = {}

        def storage(key, kind):
            if key not in loaded:
                raw = archive.read(f"{root}data/{key}")
                if kind == "bfloat16":  # NumPy has no bfloat16: widen to float32
                    loaded[key] = (np.frombuffer(raw, np.uint16).astype(np.uint32) << 16).view(np.float32)
                else:
                    loaded[key] = np.frombuffer(raw, kind)
            return loaded[key]

        class Reader(pickle.Unpickler):
            def find_class(self, module, name):
                if module == "collections" and name == "OrderedDict":
                    return collections.OrderedDict
                if module == "torch._utils" and name == "_rebuild_tensor_v2":
                    return _rebuild
                if module == "torch._utils" and name == "_rebuild_parameter":
                    return _parameter
                if module == "torch" and name in _KINDS:
                    return _Kind(name)
                raise pickle.UnpicklingError(f"not loading {module}.{name}: only arrays are read")

            def persistent_load(self, pid):  # ("storage", kind, key, location, size)
                if not (isinstance(pid, tuple) and pid and pid[0] == "storage"):
                    raise pickle.UnpicklingError("unexpected entry in checkpoint")
                return storage(str(pid[2]), _KINDS[str(pid[1])])

        data = Reader(archive.open(index)).load()
    if isinstance(data, dict) and isinstance(data.get("state_dict"), dict):
        data = data["state_dict"]
    return {k: v for k, v in data.items() if isinstance(v, np.ndarray)}
