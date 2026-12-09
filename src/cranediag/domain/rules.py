"""Side-effect free and three-valued rule interpreter."""
import operator

OPS = {"eq": operator.eq, "ne": operator.ne, "lt": operator.lt, "le": operator.le,
       "gt": operator.gt, "ge": operator.ge}

def evaluate(node, sample):
    if "not" in node:
        value = evaluate(node["not"], sample)
        return None if value is None else not value
    for key, decisive in (("all", False), ("any", True)):
        if key in node:
            result = [evaluate(child, sample) for child in node[key]]
            return decisive if decisive in result else None if None in result else not decisive
    item = sample(node["signal"])
    return None if item is None else OPS[node["op"]](item["value"], node["value"])


def signal_names(node):
    if "signal" in node:
        return {node["signal"]}
    if "not" in node:
        return signal_names(node["not"])
    return set().union(*(signal_names(child) for child in next(iter(node.values()))))


