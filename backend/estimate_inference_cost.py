"""Estimate electricity cost using measured AI processing time and stated assumptions."""

import argparse
import json
import math
from pathlib import Path


def estimate_cost(seconds: float, watts: float, price_per_kwh: float) -> float:
    values = (seconds, watts, price_per_kwh)
    if any(not math.isfinite(value) or value < 0 for value in values):
        raise ValueError("Time, power and price must be finite non-negative values.")
    return seconds * watts / 3_600_000 * price_per_kwh


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evaluation", type=Path, required=True, help="JSON from evaluate_dataset.py --ai")
    parser.add_argument("--watts", type=float, required=True, help="Measured or assumed system power")
    parser.add_argument("--price-per-kwh", type=float, required=True)
    parser.add_argument("--currency", required=True, help="Currency code for the electricity tariff")
    args = parser.parse_args()
    data = json.loads(args.evaluation.read_text(encoding="utf-8-sig"))
    seconds = float(data["average_ai_processing_seconds"])
    cost = estimate_cost(seconds, args.watts, args.price_per_kwh)
    print(json.dumps({"average_ai_seconds_per_document": seconds, "power_watts": args.watts,
                      "price_per_kwh": args.price_per_kwh, "currency": args.currency,
                      "estimated_electricity_cost_per_document": round(cost, 8),
                      "scope": "Electricity during AI processing only. Excludes hardware, idle time, OCR and hosting."}, indent=2))


if __name__ == "__main__":
    main()
