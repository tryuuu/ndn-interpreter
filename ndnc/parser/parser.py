from __future__ import annotations

from pathlib import Path
from typing import List

from lark import Lark, Transformer, v_args

from .ast import (
	PrintStatement, ReturnStatement, Assignment, ExprStatement,
	StringLiteral, NumberLiteral, Variable,
	ExpressInterest, FunctionCall, BinOp, UnaryOp, Program, Expr
)


def _load_grammar() -> str:
	grammar_path = Path(__file__).with_name("grammar.lark")
	return grammar_path.read_text(encoding="utf-8")


class _BuildAST(Transformer):
	@v_args(inline=True)
	def assignment_stmt(self, let_token, identifier_token, expr: Expr):
		name = str(identifier_token)
		return Assignment(name=name, expr=expr)

	@v_args(inline=True)
	def print_stmt(self, print_token, expr: Expr):
		return PrintStatement(expr=expr)

	@v_args(inline=True)
	def return_stmt(self, return_token, expr: Expr):
		return ReturnStatement(expr=expr)

	@v_args(inline=True)
	def expr_stmt(self, expr: Expr):
		return ExprStatement(expr=expr)

	@v_args(inline=True)
	def string_literal(self, string_token):
		text = str(string_token)
		if (text.startswith('"') and text.endswith('"')) or (text.startswith("'") and text.endswith("'")):
			text = text[1:-1]
		return StringLiteral(value=text)

	@v_args(inline=True)
	def number_literal(self, num_token):
		s = str(num_token)
		return NumberLiteral(value=int(s) if '.' not in s else float(s))

	@v_args(inline=True)
	def variable(self, identifier_token):
		name = str(identifier_token)
		return Variable(name=name)

	@v_args(inline=True)
	def interest_expr(self, interest_token, string_token):
		text = str(string_token)
		if (text.startswith('"') and text.endswith('"')) or (text.startswith("'") and text.endswith("'")):
			text = text[1:-1]
		return ExpressInterest(name=text)

	@v_args(inline=True)
	def interest_var_expr(self, interest_token, identifier_token):
		return ExpressInterest(name=str(identifier_token), name_is_var=True)

	def call_expr(self, items):
		name = str(items[0])
		args = list(items[1:])
		return FunctionCall(name=name, args=args)

	@v_args(inline=True)
	def add_expr(self, left, right):
		return BinOp(op="+", left=left, right=right)

	@v_args(inline=True)
	def sub_expr(self, left, right):
		return BinOp(op="-", left=left, right=right)

	@v_args(inline=True)
	def mul_expr(self, left, right):
		return BinOp(op="*", left=left, right=right)

	@v_args(inline=True)
	def div_expr(self, left, right):
		return BinOp(op="/", left=left, right=right)

	@v_args(inline=True)
	def neg_expr(self, operand):
		return UnaryOp(op="-", operand=operand)

	def start(self, stmts):
		if isinstance(stmts, list):
			return stmts
		else:
			return [stmts]


# Skip the intermediate parse tree and build the AST directly for better performance.
_PARSER = Lark(_load_grammar(), start="start", parser="lalr", transformer=_BuildAST())


def parse(source: str) -> Program:
	return _PARSER.parse(source)
