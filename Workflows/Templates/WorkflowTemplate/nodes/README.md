# <WorkflowName> custom nodes

Optional callables used by this flow's graph (TRANSFORM fns,
condition predicates, sub-workflow helpers).

```python
# nodes/helpers.py
def route_by_intent(state) -> dict:
    return {"intent": state.vars.get("intent", "general")}
```
