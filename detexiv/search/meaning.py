"""Turn texts into vectors. The more similar the meaning, the more similar the vectors.

If a change in this module leads to other vectors for papers, they need another NAME.
"""

import unicodedata
from pathlib import Path
from threading import Lock

import numpy as np
import openvino
from tokenizers import Tokenizer

from .model_files import download

# Vectors can only be compared if they have the same name. Changing it makes every
# installation compute the vectors of all its papers again, which can take hours.
NAME = "mdbr-leaf-ir-1"

# The model gives 768 numbers. It was trained so that the first ones are enough.
SIZE = 256
MAX_TOKENS = 512  # The model was not trained with longer texts.
PROMPT = "Represent this sentence for searching relevant passages: "

# OpenVINO keeps memory for every length of texts that it has seen. Filling up texts to
# a multiple of this number of tokens leaves only a few lengths.
LENGTH_STEP = 32

# More threads are hardly faster, and they are much slower if the time on the processors
# is limited, as with "docker run --cpus 2".
MAX_THREADS = 4

# If two threads ask OpenVINO for the first time at the same moment, they can wait for
# each other forever. Taking turns costs nothing, because it reads one text at a time.
turn = Lock()


class Model:
    """The model from model_files.py. Several threads can use it at the same time."""

    def __init__(self, folder: Path, exact: bool = False):
        """Load the model from a folder, and download it first if it is not there.

        Some processors calculate with shorter numbers, because it is faster. "exact"
        turns this off, so that vectors are almost the same on all processors.
        """
        download(folder)
        self.tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
        self.tokenizer.enable_truncation(MAX_TOKENS)
        self.tokenizer.enable_padding(pad_to_multiple_of=LENGTH_STEP)
        options = {
            "INFERENCE_NUM_THREADS": MAX_THREADS,
            # With this optimization, two threads of OpenVINO change the same table when
            # the model runs for the first time. That sometimes crashes the program.
            "SNIPPETS_MODE": "DISABLE",
        }
        if exact:
            options["INFERENCE_PRECISION_HINT"] = "f32"
        self.network = openvino.Core().compile_model(
            folder / "model_fp16.onnx", "CPU", options
        )

    def read_paper(self, title: str, abstract: str) -> np.ndarray:
        """Return the vector of a paper."""
        return self.read(f"{title}\n{abstract}")

    def read_question(self, question: str) -> np.ndarray | None:
        """Return a vector that is similar to those of papers that answer a question.

        The model only knows English. For other scripts, there is no vector, because it
        would be similar to papers that have nothing to do with the question.
        """
        if not can_read(question):
            return None
        return self.read(PROMPT + unicodedata.normalize("NFKC", question))

    def read(self, text):
        # One text at a time is as fast as many, and it needs the least memory.
        encoding = self.tokenizer.encode(text)
        inputs = {
            "input_ids": np.array([encoding.ids]),
            "attention_mask": np.array([encoding.attention_mask]),
            "token_type_ids": np.array([encoding.type_ids]),
        }
        with turn:
            outputs = self.network.create_infer_request().infer(inputs)
            vector = outputs["sentence_embedding"][0, :SIZE]
        return vector / np.linalg.norm(vector)


def can_read(text: str) -> bool:
    """Return whether the model knows the script of a text."""
    # People copy texts from PDF files, which can have special letters such as "𝛽".
    return all(map(is_familiar, unicodedata.normalize("NFKC", text)))


def is_familiar(character):
    """Return whether English texts could contain a character."""
    name = unicodedata.name(character, "")
    return not character.isalpha() or name.startswith(("LATIN", "GREEK", "MODIFIER"))
