from sqlglot import exp


def ident(node: exp.Expression | None) -> str:
    """PostgreSQL folds unquoted names to lower case."""
    if node is None:
        return ""
    return node.name if getattr(node, "quoted", False) or node.args.get("quoted") else node.name.lower()
