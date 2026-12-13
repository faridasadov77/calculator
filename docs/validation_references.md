# Independent finance and health validation

Run `python -m pytest tests/test_finance_health_references.py`. These tests run
in the normal pytest/CI suite, offline, without new dependencies. They supplement
`test_offline_calculators.py`; they are not a certification of financial or
clinical suitability.

## Published references and fixed examples

The URLs below identify the reference material; tests never fetch live pages.
Pages may change or redirect. No production function is used to generate an
expected result.

| Reference | Check and precision |
| --- | --- |
| [SEC Investor.gov, Compound Interest](https://www.investor.gov/introduction-investing/investing-basics/investment-products/savings-and-investment-products/compound-interest) | Published $100, 5% annual example: $105 after one year, $110.25 after two. Tests assert cents exactly, and contrast the $110 simple-interest result. |
| [NHS, What is the body mass index (BMI)?](https://www.nhs.uk/common-health-questions/lifestyle/what-is-the-body-mass-index-bmi/) | Published 70 kg, 1.75 m example: BMI 22.9 to one decimal. The API returns 22.86; rounding that to the source's precision must give 22.9. The source's coarse precision alone does not validate the second decimal. |
| [CDC, Adult BMI Categories](https://www.cdc.gov/bmi/adult-calculator/bmi-categories.html) | Adult thresholds: underweight <18.5, healthy weight [18.5,25), overweight [25,30), obesity >=30. Synthetic exact-boundary tests check both sides, even when displayed BMI is identical. |
| [Mifflin et al., 1990, A new predictive equation for resting energy expenditure in healthy individuals](https://doi.org/10.1093/ajcn/51.2.241) | Formula provenance, **not a published worked patient example**. Tests use synthetic profiles and the simplified equation `10W + 6.25H - 5A + s`, where W is kg, H is cm, A is years, s is +5 (male) or -161 (female). The original regression coefficients (9.99W and -4.92A) must not be substituted into this simplified implementation's oracle. |
| [OpenStax, Principles of Finance, 8.1: Perpetuities and Annuities](https://openstax.org/books/principles-finance/pages/8-1-perpetuities-and-annuities) | Ordinary-annuity present/future-value formulas underpin synthetic loan and contribution checks. No synthetic loan or annuity fixture is represented as a worked example copied from this source. |

## Independent arithmetic and assumptions

The oracle uses Python `fractions.Fraction` and integer quotient/remainder
rounding. It does not import production rounding helpers, Decimal contexts,
activity-factor tables, or private formula implementations. All numerical
assertions are exact at the API's documented output precision, not broad
relative tolerances. Random loan inputs use a fixed seed for reproducibility.

* **Loans:** fully amortizing, fixed nominal annual percentage divided by 12,
  equal monthly periods, payments at period end. The oracle computes payment as
  principal divided by the sum of discounted unit payments, rather than copying
  the production growth-factor expression. An exact rational cents ledger then
  checks every row, extras, early payoff, monthly rounded interest, and final
  adjusted installment. No fees, insurance, taxes, APR conversion, variable
  rates, daily accrual, or calendar/day-count convention is modeled.
* **Compounding:** nominal annual rate divided by the selected frequency,
  equal deposits once per compounding period. A closed-form annuity oracle is
  compared with production's iterative accumulation for annual, quarterly,
  monthly, and daily frequencies, both deposit timings, and zero rate. Inputs
  are cents-rounded, but intermediate balances are **not** cents-rounded each
  period. Only the final balance is; real accounts may use different posting
  policies. No returns, fees, or tax forecasts are implied.
* **Simple interest, tax, discount, tip:** synthetic half-cent checks exercise
  just below, at, and just above a tie. Monetary inputs are rounded first, and
  monetary outputs use half-up, not half-even or truncation. Equal bill splits
  are individually rounded: their sum need not equal the bill. These functions
  do not model jurisdiction-specific tax law or allocate remainder cents.
* **BMI:** kg/m², rounded to 0.01 for display; categories use the **unrounded**
  value. Healthy-weight outputs use BMI 18.5 and 24.9 and round to 0.1 kg. The
  upper displayed weight is not the mathematical exclusive BMI-25 boundary.
  Adult cutoffs are not pediatric percentiles or a diagnosis and are not a
  pregnancy/body-composition assessment.
* **BMR/TDEE:** simplified Mifflin–St Jeor, whole kcal/day half-up. Synthetic
  profiles check both sex adjustments and all five activity multipliers
  (1.2, 1.375, 1.55, 1.725, 1.9), including half-kcal boundaries. TDEE multiplies
  the **already rounded BMR**, then rounds again. These activity factors are
  application assumptions, not coefficients validated by the Mifflin study.
  Accepted input ages do not imply clinical validity across that age range.
  These estimates are not medical advice or individualized dietary targets.

A hostile caller Decimal precision/rounding test also checks that representative
results remain independent of ambient numeric settings. These finite examples
and exact synthetic oracles increase regression confidence; they do not prove
all inputs or validate the underlying empirical models for every population.
