"""Bounded arithmetic interpreter. No eval, names, calls or attribute access."""
import ast
import operator
from fractions import Fraction


class CalculatorError(ValueError):
    pass


OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
       ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv,
       ast.Mod: operator.mod, ast.Pow: operator.pow}
MAX_BITS = 1024


def bounded(value):
    value = Fraction(value)
    if max(value.numerator.bit_length(), value.denominator.bit_length()) > MAX_BITS:
        raise CalculatorError("Arithmetic result exceeds size limit.")
    return value


def calculate(expression):
    if len(expression) > 256:
        raise CalculatorError("Expression exceeds length limit.")
    try:
        tree = ast.parse(expression.strip(), mode="eval")
        if sum(1 for _ in ast.walk(tree)) > 64:
            raise CalculatorError("Expression exceeds complexity limit.")

        def visit(node):
            if isinstance(node, ast.Constant) and type(node.value) in (int, float):
                return bounded(Fraction(str(node.value)))
            if isinstance(node, ast.UnaryOp) and type(node.op) in (ast.UAdd, ast.USub):
                value = visit(node.operand)
                return bounded(-value if isinstance(node.op, ast.USub) else value)
            if isinstance(node, ast.BinOp) and type(node.op) in OPS:
                left, right = visit(node.left), visit(node.right)
                if isinstance(node.op, ast.Pow):
                    if right.denominator != 1 or abs(right) > 64:
                        raise CalculatorError("Exponent must be an integer between -64 and 64.")
                    right = int(right)
                    if max(left.numerator.bit_length(), left.denominator.bit_length()) * abs(right) > MAX_BITS:
                        raise CalculatorError("Power exceeds size limit.")
                return bounded(OPS[type(node.op)](left, right))
            raise CalculatorError("Only numeric arithmetic is supported.")

        return str(visit(tree.body))
    except CalculatorError:
        raise
    except (SyntaxError, ValueError, ArithmeticError, RecursionError, OverflowError):
        raise CalculatorError("Invalid arithmetic expression.") from None
