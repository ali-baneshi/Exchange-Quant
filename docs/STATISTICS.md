# Schema-v8 Statistical Protocol

## Estimand and scores

The observed outcome for a window is the number of aggressor-buy trades divided
by all labeled trades. It is a trade-count fraction, not buy volume, the future
price direction, a trading return, or a probability of profit. Labels retain
buy/sell counts and quantities, but the reported probability scores use counts.

The primary descriptive score is binomial negative log-likelihood summed over
buy and sell trades and divided by the total number of trades across windows.
It is therefore trade-weighted. The reported Brier score is the mean squared
difference between forecast probability and each window's buy ratio; MAE is the
corresponding mean absolute difference. Those two statistics weight each window
equally. MAE is not a proper probability score. Calibration intercept and slope
are attempted only when enough varied, interior probabilities are available;
small or nearly constant samples cannot establish calibration.

Supported frozen comparators include a development-set prior, flow persistence,
and regularized logistic regression. Choose the primary comparator before
collection; selecting the weakest observed baseline afterwards invalidates that
comparison.

## Inference and sample size

The report computes a per-window, per-trade NLL difference for paired inference
and gives those windows equal weight. This is not necessarily the difference
between the aggregate trade-weighted NLLs. For at least three aligned rows and
an available comparator it calculates an intercept-only Newey-West HAC estimate,
lag sensitivity, and circular moving-block bootstrap sensitivity. Numerical
output from three or five windows is not a reliable demonstration of a model
advantage. Dependence, nonstationarity, missingness, and model or protocol
selection still affect interpretation.

`exchange-q power` uses a normal-approximation calculation and an assumed
autocorrelation adjustment. Its target depends on the supplied effect size,
variance, dependence, alpha, and power; no fixed value such as 11 or 720 is
universally powered. Record those assumptions and use a fixed stopping rule
chosen before primary collection.

Preregistration, no performance-based early stopping, and multiplicity control
are research protocol requirements, not facts the software can establish from
a study file. The report does not automatically validate preregistration or
correct for trying many models, symbols, horizons, segments, or stopping times.
Diagnostic-mode scores do not become primary evidence merely because an
analysis or a numerical verdict is printed.

The `doctor` holdout gate evaluates the last 20% of its supplied dataset. If
that is the dataset used for fitting, those same rows fitted the model's
calibration; the gate is not an independent post-calibration test. Primary
prospective results or a genuinely separate evaluation set are needed to assess
generalization without that reuse.

## Claim boundary

Report the dataset and capture provenance, mode, artifact, eligible and excluded
counts with reasons, comparator, full scoring definitions, uncertainty, and
sensitivity analyses. Do not combine incompatible schema or policy revisions.
The dataset builder's zero decision lead and nonempty-label threshold differ
from the five-second lead and 30-trade default in primary runs, so assess these
shifts before attributing observed performance to a
prospective protocol. Accuracy does not establish execution quality, returns, or
profitability; fees, orders, and positions are outside this evaluator.
