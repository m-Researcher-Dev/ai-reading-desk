"""ساخت یک PDF نمونه انگلیسی برای آزمایش برنامه (متن قابل انتخاب، فرمول و واژگان علمی)."""
from __future__ import annotations

from pathlib import Path

import pymupdf as fitz

PAGES = [
    [
        "1 Introduction to Learning Systems",
        "",
        "Machine learning attempts to distill patterns from data so that a model can generalize to unseen examples. "
        "The learning process adjusts the parameters of a function to reduce the empirical risk on the training set. "
        "Generalization is the ability of a model to perform well on new data that was not used during training.",
        "",
        "A central challenge is the bias-variance tradeoff. Models that are too simple underfit the data, while "
        "models that are too flexible may memorize noise and overfit. Regularization adds a penalty to the objective "
        "and encourages smaller weights.",
        "",
        "In this book we study the mathematical foundations of machine learning. The gradient of the loss function "
        "guides the optimization algorithm toward a local minimum. Deep neural networks compose many simple functions "
        "and learn hierarchical representations.",
    ],
    [
        "2 Linear Models and Optimization",
        "",
        "Consider a dataset of n examples. Linear regression predicts a target as a weighted sum of input features. "
        "The least squares objective minimizes the squared error between predictions and targets:",
        "",
        "    L(w) = ||X w - y||^2",
        "",
        "The gradient of the loss with respect to the weight vector is computed by matrix multiplication. "
        "Gradient descent repeatedly updates the parameters in the opposite direction of the gradient. "
        "The learning rate controls the step size of each update.",
        "",
        "Matrices and vectors provide a compact language for linear models. The matrix inverse, eigenvalues and "
        "singular values describe the geometry of linear transformations. In practice numerical stability matters "
        "when the design matrix is ill-conditioned.",
    ],
    [
        "3 Probability and Inference",
        "",
        "Probability theory quantifies uncertainty. A random variable maps outcomes to real values, and a probability "
        "distribution describes how likely each value is. The expectation is the weighted average of values under "
        "the distribution. Maximum likelihood estimation chooses parameters that make the observed data most probable.",
        "",
        "Bayesian inference treats parameters as random variables and updates a prior distribution with evidence "
        "using Bayes rule. The posterior combines prior knowledge and observed data. Sampling methods approximate "
        "posterior expectations when exact inference is intractable.",
        "",
        "These concepts form the vocabulary of modern machine learning. Understanding the assumptions behind each "
        "method helps researchers select appropriate models and diagnose failures.",
    ],
]


def make_sample_pdf(path: str | Path) -> Path:
    dest = Path(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    doc = fitz.open()
    for page_lines in PAGES:
        page = doc.new_page(width=595, height=842)
        page.insert_text((56, 64), page_lines[0], fontsize=20, fontname="helv")
        y = 100
        for line in page_lines[1:]:
            if not line.strip():
                y += 10
                continue
            rect = fitz.Rect(56, y, 540, y + 120)
            text = line.strip()
            used = page.insert_textbox(rect, text, fontsize=11, fontname="helv", lineheight=1.35)
            if used < 0:
                page.insert_textbox(fitz.Rect(56, y, 540, y + 200), text, fontsize=11, fontname="helv", lineheight=1.35)
                y += 210
            else:
                lines = max(1, int((120 - used) / (11 * 1.35)) + 1)
                y += int(lines * 11 * 1.35) + 12
        page.insert_text((56, 810), f"Page {len(doc)}", fontsize=9, fontname="helv", color=(0.4, 0.4, 0.4))
    doc.set_metadata({"title": "Mathematics for Learning Systems (Sample)", "author": "AI Reading Desk Sample"})
    doc.save(str(dest))
    doc.close()
    return dest


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    created = make_sample_pdf(root / "data" / "sample" / "sample-machine-learning.pdf")
    print(created)
