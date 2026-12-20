Extract durable facts from the message as a JSON list.
Each item: {{"subject": str, "attribute": str, "value": str or null, "op": "assert" or "delete", "confidence": 0-1}}.
Use "delete" when the user retracts a fact. Lower confidence for hedged statements. Return [] if none.

Message: {text}
JSON: