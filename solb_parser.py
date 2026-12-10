"""
Solb syntax analyzer (recursive descent parser).

Usage:
    python parser.py program.solb
    python parser.py program.solb -o "PARSE TREE.txt"
    python parser.py program.solb --json        # problems as JSON (for a UI)

It runs the lexer, then parses the tokens with one function per grammar rule.
It prints the parse tree and a list of problems (lexical + syntax errors, each
with line, column and length so an editor can underline them).

Other code (for example a UI) can call analyze(source_text) and read
result.tree and result.diagnostics.
"""

import argparse
import json
import os
import sys
from dataclasses import dataclass, field, asdict

from lexer import tokenize, Token

# --------------------------------------------------------------------------
# Results
# --------------------------------------------------------------------------


@dataclass
class Diagnostic:
    line: int
    col: int
    length: int
    message: str
    severity: str = "error"
    source: str = "syntax"        # "lexical" or "syntax"


class Node:
    """A parse-tree node: a label, optional text, and child nodes."""

    def __init__(self, label, text=None, children=None, tok=None):
        self.label = label
        self.text = text
        self.children = list(children) if children else []
        self.line = tok.line if tok else None
        self.col = tok.col if tok else None

    def __str__(self):
        return self.label if self.text is None else f"{self.label}: {self.text}"


def render_tree(node):
    """ASCII drawing of the tree (ASCII only so any terminal can print it)."""
    lines = [str(node)]

    def walk(n, prefix):
        for i, child in enumerate(n.children):
            last = i == len(n.children) - 1
            lines.append(f"{prefix}{'`-- ' if last else '|-- '}{child}")
            walk(child, prefix + ("    " if last else "|   "))

    walk(node, "")
    return "\n".join(lines)


@dataclass
class ParseResult:
    tokens: list
    tree: Node
    diagnostics: list = field(default_factory=list)
    # lexer segments (for the DFA trace)
    segs: list = field(default_factory=list)
    lc: object = None                          # offset -> (line, col) helper
    hidden_errors: int = 0                     # errors held back by first_error_only

    def problems_as_dicts(self):
        return [asdict(d) for d in self.diagnostics]


class ParseError(Exception):
    """Raised after a syntax error has been recorded; used for recovery."""

    def __init__(self, message, line=None, col=None):
        super().__init__(message)
        self.message = message
        self.line = line       # where the error was reported; lets an Error
        self.col = col         # node in the tree be ordered against the others


# --------------------------------------------------------------------------
# Grammar tables
# --------------------------------------------------------------------------

BIN_LEVELS = [  # loosest to tightest, as in the grammar's expression section
    {"LOGIC_OR"},
    {"LOGIC_AND"},
    {"REL_EQUAL", "REL_NOT_EQUAL"},
    {"REL_LESS", "REL_GREATER", "REL_LESS_EQUAL", "REL_GREATER_EQUAL"},
    {"BIT_OR"},
    {"BIT_XOR"},
    {"BIT_AND"},
    {"BIT_SHL", "BIT_SHR"},
    {"ARITH_ADD", "ARITH_SUB"},
    {"ARITH_MUL", "ARITH_DIV", "ARITH_MOD"},
]
PREFIX_OPS = {"ARITH_SUB", "LOGIC_NOT", "BIT_NOT", "UNARY_INC", "UNARY_DEC"}
ASSIGN_OPS = {"ASSIGN_OP", "ASSIGN_ADD", "ASSIGN_SUB", "ASSIGN_MUL",
              "ASSIGN_DIV", "ASSIGN_MOD", "ASSIGN_AND", "ASSIGN_OR",
              "ASSIGN_XOR", "ASSIGN_SHL", "ASSIGN_SHR"}
LITERALS = {"INTEGER": "Integer", "DECIMAL": "Decimal",
            "ASSET_LITERAL": "AssetLiteral", "HEX_LITERAL": "HexLiteral",
            "STRING_LITERAL": "String", "BOOL_LITERAL": "Bool"}
MEMBER_STARTS = {"struct", "enum", "event", "error", "construct",
                 "constructor", "def", "define", "batch", "refund", "asset"}
STMT_STARTS = {"if", "for", "while", "return", "emit", "revert", "require",
               "accept", "cancel", "offer", "swap", "order"}
TRADE_STARTS = {"offer", "swap", "order"}


# Reserved words, grouped the way the grammar uses them. The parser recognises
# reserved words by their spelling, so it keeps working even if the lexer's
# token names for keywords change (e.g. DATA_TYPE -> TYPE_UINT).
KEYWORD_GROUPS = {
    "DATA_TYPE": "uint uint8 uint16 uint32 uint64 uint128 uint256 "
                 "int int8 int16 int32 int64 int128 int256 "
                 "bool boolean address string str bytes asset enum struct "
                 "mapping ledger roster deci",
    "KEYWORD": "contract constructor construct def define if else for while "
               "return import new event error emit require void copy revert "
               "indexed",
    "ACCESS_SPECIFIER": "external internal private public",
    "MUTABILITY": "pure view payable",
    "DATA_LOCATION": "storage memory calldata",
    "TRADINGFUNC": "offer accept order swap batch refund timeout cancel",
    "ASSET_BINDER": "erc20",
    "CONTEXT_KEYWORD": "partial buy gascontext bytecodecontext",
    "GLOBAL": "msg block sender value",
    "BOOL_LITERAL": "true false",
}
KEYWORD_CATEGORY = {w: cat for cat, words in KEYWORD_GROUPS.items()
                    for w in words.split()}
POSITIONAL = {"partial", "buy"}     # the lexer decides if these are keywords
LITERAL_TYPES = {"INVALID", "EOF", "INTEGER", "DECIMAL", "ASSET_LITERAL",
                 "HEX_LITERAL", "STRING_LITERAL", "DURATION"}


def token_category(tok):
    """The grammar category of a token (what the parser and the IDE colours
    use). Reserved words are classified by spelling; everything else keeps the
    lexer's own token type."""
    if tok.type in LITERAL_TYPES:
        return tok.type
    category = KEYWORD_CATEGORY.get(tok.lexeme)
    if category is None:
        return tok.type
    if tok.lexeme in POSITIONAL and tok.type == "IDENTIFIER":
        return "IDENTIFIER"         # not in keyword position: a plain name
    return category


def describe(tok):
    return "end of file" if tok.type == "EOF" else f"'{tok.lexeme}'"


# --------------------------------------------------------------------------
# Parser
# --------------------------------------------------------------------------

class Parser:
    def __init__(self, all_tokens, eof):
        # INVALID tokens were already reported by the lexer. The parser skips
        # them, but remembers where they were so it does not report a second,
        # confusing error right next to one.
        self.toks, self.gap = [], []
        pending = False
        for t in all_tokens:
            if t.type == "INVALID":
                pending = True
                continue
            self.toks.append(Token(token_category(t), t.lexeme, t.line, t.col))
            self.gap.append(pending)
            pending = False
        self.toks.append(eof)
        self.gap.append(pending)
        self.i = 0
        self.errors = []
        self._seen = set()

    # ---- token helpers ---------------------------------------------------
    @property
    def cur(self):
        return self.toks[self.i]

    def peek(self, k=1):
        return self.toks[min(self.i + k, len(self.toks) - 1)]

    def advance(self):
        t = self.toks[self.i]
        if t.type != "EOF":
            self.i += 1
        return t

    def at(self, lexeme):
        """Current token is this operator/delimiter/keyword."""
        t = self.cur
        return t.lexeme == lexeme and t.type != "IDENTIFIER" \
            and t.type != "STRING_LITERAL"

    def is_kw(self, tok, lexeme):
        return tok.lexeme == lexeme and tok.type not in ("IDENTIFIER",
                                                         "STRING_LITERAL")

    # ---- errors ----------------------------------------------------------
    def fail(self, message):
        tok = self.cur
        prev = self.toks[self.i - 1] if self.i > 0 else None
        if prev is not None and (tok.type == "EOF" or tok.line > prev.line):
            line, col, length = prev.line, prev.col + len(prev.lexeme), 1
        else:
            line, col, length = tok.line, tok.col, max(1, len(tok.lexeme))
        full = f"{message} but found {describe(tok)}"
        key = (line, col, message)
        suppressed = self.gap[self.i]      # an INVALID token is right here
        if key not in self._seen and not suppressed:
            self._seen.add(key)
            self.errors.append(Diagnostic(line, col, length, full))
        raise ParseError(full, line, col)

    def expect(self, lexeme, context=""):
        if self.at(lexeme):
            return self.advance()
        self.fail(f"expected '{lexeme}'" + (f" {context}" if context else ""))

    def expect_type(self, tok_type, what):
        if self.cur.type == tok_type:
            return self.advance()
        self.fail(f"expected {what}")

    def expect_word(self, word):
        """An identifier with a specific spelling, e.g. amount / price."""
        if self.cur.type == "IDENTIFIER" and self.cur.lexeme == word:
            return self.advance()
        self.fail(f"expected '{word}'")

    # ---- error recovery (panic mode) ---------------------------------------
    def _skip(self, stop_words, stop_types, began):
        # began = token index where the failed construct started. Once some
        # progress was made past it, a new statement/member keyword is a safe
        # place to resume (this is what happens after a missing ';').
        depth = 0
        while self.cur.type != "EOF":
            t = self.cur
            if t.lexeme == "{" and t.type == "LBRACE":
                depth += 1
            elif t.type == "RBRACE":
                if depth == 0:
                    return
                depth -= 1
                self.advance()
                if depth == 0:
                    return
                continue
            elif t.type == "DEL_SEMICOL" and depth == 0:
                self.advance()
                return
            elif depth == 0 and self.i > began and (
                    (t.lexeme in stop_words and t.type != "IDENTIFIER")
                    or t.type in stop_types):
                return
            self.advance()

    def sync_statement(self, began):
        self._skip(STMT_STARTS, {"DATA_TYPE"}, began)

    def sync_member(self, began):
        self._skip(MEMBER_STARTS, {"DATA_TYPE"}, began)

    # ---- program structure -------------------------------------------------
    def parse_program(self):
        root = Node("Program")
        try:
            while self.at("import"):
                root.children.append(self.parse_import())
            root.children.append(self.parse_contract())
            if self.cur.type != "EOF":
                self.fail("expected end of file after the contract")
        except ParseError as e:
            root.children.append(Node("Error", e.message, tok=e))
        return root

    def parse_import(self):
        t = self.advance()
        path = self.expect_type(
            "STRING_LITERAL", "a string path after 'import'")
        self.expect(";", "after import")
        return Node("ImportDecl", path.lexeme, tok=t)

    def parse_contract(self):
        t = self.expect("contract")
        name = self.expect_type("IDENTIFIER", "a contract name")
        node = Node("ContractDecl", name.lexeme, tok=t)
        self.expect("{", "after the contract name")
        while not self.at("}") and self.cur.type != "EOF":
            before = self.i
            try:
                node.children.append(self.parse_member())
            except ParseError as e:
                node.children.append(Node("Error", e.message, tok=e))
                self.sync_member(before)
                if self.i == before and not self.at("}"):
                    self.advance()
        self.expect("}", "to close the contract")
        return node

    def type_start(self):
        t = self.cur
        return (t.type == "DATA_TYPE" and t.lexeme not in ("enum", "struct")) \
            or t.type == "IDENTIFIER"

    def parse_member(self):
        t = self.cur
        lx = t.lexeme
        kw = t.type != "IDENTIFIER"
        if kw and lx == "asset" and self.peek().type == "IDENTIFIER":
            return self.parse_asset_binding()
        if kw and lx == "struct":
            return self.parse_struct()
        if kw and lx == "enum":
            return self.parse_enum()
        if kw and lx == "event":
            return self.parse_event()
        if kw and lx == "error":
            return self.parse_error_decl()
        if kw and lx in ("construct", "constructor"):
            return self.parse_constructor()
        if kw and lx in ("def", "define"):
            return self.parse_function()
        if kw and lx == "batch":
            return self.parse_batch()
        if kw and lx == "refund":
            self.advance()
            return Node("RefundBlock", tok=t, children=[self.parse_block()])
        if self.type_start():
            return self.parse_state_var()
        self.fail("expected a declaration (variable, struct, enum, event, "
                  "error, constructor, def, batch or refund)")

    def parse_asset_binding(self):
        t = self.advance()                       # asset
        name = self.expect_type("IDENTIFIER", "an asset symbol")
        self.expect("=", "after the asset symbol")
        self.expect_type(
            "ASSET_BINDER", "'erc20' (asset X = erc20(address, decimals);)")
        self.expect("(", "after 'erc20'")
        addr = self.expect_type("HEX_LITERAL", "a hex token address")
        self.expect(",", "after the token address")
        dec = self.expect_type("INTEGER", "the token decimals")
        self.expect(")")
        self.expect(";", "after the asset binding")
        return Node("AssetBinding", name.lexeme, tok=t, children=[
            Node("Address", addr.lexeme), Node("Decimals", dec.lexeme)])

    def parse_struct(self):
        t = self.advance()
        name = self.expect_type("IDENTIFIER", "a struct name")
        node = Node("StructDecl", name.lexeme, tok=t)
        self.expect("{", "after the struct name")
        while True:
            ftype = self.parse_type()
            fname = self.expect_type("IDENTIFIER", "a field name")
            self.expect(";", "after the field")
            node.children.append(Node("Field", fname.lexeme, [ftype]))
            if self.at("}") or self.cur.type == "EOF":
                break
        self.expect("}", "to close the struct")
        return node

    def parse_enum(self):
        t = self.advance()
        name = self.expect_type("IDENTIFIER", "an enum name")
        node = Node("EnumDecl", name.lexeme, tok=t)
        self.expect("{", "after the enum name")
        node.children.append(Node("Value", self.expect_type(
            "IDENTIFIER", "an enum value").lexeme))
        while self.at(","):
            self.advance()
            node.children.append(Node("Value", self.expect_type(
                "IDENTIFIER", "an enum value").lexeme))
        self.expect("}", "to close the enum")
        return node

    def parse_event(self):
        t = self.advance()
        name = self.expect_type("IDENTIFIER", "an event name")
        node = Node("EventDecl", name.lexeme, tok=t)
        self.expect("(", "after the event name")
        if not self.at(")"):
            while True:
                ptype = self.parse_type()
                indexed = self.is_kw(self.cur, "indexed")
                if indexed:
                    self.advance()
                pname = self.expect_type("IDENTIFIER", "a parameter name")
                node.children.append(Node(
                    "EventParam", pname.lexeme +
                    (" (indexed)" if indexed else ""),
                    [ptype]))
                if not self.at(","):
                    break
                self.advance()
        self.expect(")")
        self.expect(";", "after the event declaration")
        return node

    def parse_error_decl(self):
        t = self.advance()
        name = self.expect_type("IDENTIFIER", "an error name")
        node = Node("ErrorDecl", name.lexeme, tok=t)
        self.expect("(", "after the error name")
        if not self.at(")"):
            while True:
                if self.cur.lexeme in ("gascontext", "bytecodecontext") \
                        and self.cur.type == "CONTEXT_KEYWORD":
                    node.children.append(
                        Node("Context", self.advance().lexeme))
                else:
                    node.children.append(self.parse_param())
                if not self.at(","):
                    break
                self.advance()
        self.expect(")")
        self.expect(";", "after the error declaration")
        return node

    def parse_constructor(self):
        t = self.advance()
        node = Node("ConstructorDecl", tok=t)
        self.expect("(", "after 'constructor'")
        node.children.append(self.parse_params_until_paren())
        node.children.append(self.parse_block())
        return node

    def parse_function(self):
        t = self.advance()                       # def / define
        if self.is_kw(self.cur, "void"):
            ret = Node("ReturnType", self.advance().lexeme)
        else:
            ret = Node("ReturnType", children=[self.parse_type()])
        name = self.expect_type("IDENTIFIER", "a function name")
        node = Node("FunctionDecl", name.lexeme, tok=t, children=[ret])
        self.expect("(", "after the function name")
        node.children.append(self.parse_params_until_paren())
        node.children.append(Node("Visibility", self.expect_type(
            "ACCESS_SPECIFIER",
            "visibility (public, external, internal or private)").lexeme))
        if self.cur.type == "MUTABILITY":
            node.children.append(Node("Mutability", self.advance().lexeme))
        node.children.append(self.parse_block())
        return node

    def parse_params_until_paren(self):
        """Parameters after '(' up to and including ')'."""
        params = Node("Params")
        if not self.at(")"):
            params.children.append(self.parse_param())
            while self.at(","):
                self.advance()
                params.children.append(self.parse_param())
        self.expect(")", "to close the parameter list")
        return params

    def parse_param(self):
        ptype = self.parse_type()
        kids = [ptype]
        if self.cur.type == "DATA_LOCATION":
            kids.append(Node("Location", self.advance().lexeme))
        name = self.expect_type("IDENTIFIER", "a parameter name")
        return Node("Param", name.lexeme, kids)

    def parse_state_var(self):
        t = self.cur
        vtype = self.parse_type()
        vis = self.expect_type(
            "ACCESS_SPECIFIER",
            "visibility (public, external, internal or private) after the type")
        name = self.expect_type("IDENTIFIER", "a variable name")
        node = Node("StateVarDecl", name.lexeme, tok=t, children=[
            vtype, Node("Visibility", vis.lexeme)])
        if self.at("="):
            self.advance()
            node.children.append(
                Node("Initializer", children=[self.parse_expression()]))
        self.expect(";", "after the variable declaration")
        return node

    def parse_batch(self):
        t = self.advance()
        name = self.expect_type("IDENTIFIER", "a batch name")
        node = Node("BatchDecl", name.lexeme, tok=t)
        self.expect("(", "after the batch name")
        node.children.append(self.parse_params_until_paren())
        self.expect("{", "to open the batch")
        while True:
            node.children.append(self.parse_batch_item())
            if self.at("}") or self.cur.type == "EOF":
                break
        self.expect("}", "to close the batch")
        return node

    def parse_batch_item(self):
        t = self.cur
        if self.is_trade_start():
            return self.parse_trade()
        if t.type == "IDENTIFIER" and self.peek().type == "LPAREN":
            return self.parse_call_stmt()
        self.fail("expected a trading statement or a function call in the batch")

    def parse_call_stmt(self):
        name = self.advance()
        self.expect("(")
        args = self.parse_args_until_paren()
        self.expect(";", "after the call")
        return Node("CallStmt", name.lexeme, tok=name, children=[args])

    # ---- types -----------------------------------------------------------
    def parse_type(self):
        t = self.cur
        if t.type == "DATA_TYPE" and t.lexeme in ("mapping", "ledger"):
            self.advance()
            self.expect("(", f"after '{t.lexeme}'")
            key = self.parse_type()
            self.expect_type("ARROW", "'=>' between the key and value types")
            val = self.parse_type()
            self.expect(")")
            node = Node("MappingType" if t.lexeme == "mapping" else "LedgerType",
                        tok=t, children=[key, val])
        elif t.type == "DATA_TYPE" and t.lexeme == "roster":
            self.advance()
            self.expect("(", "after 'roster'")
            elem = self.parse_type()
            self.expect(",", "before the roster capacity")
            cap = self.expect_type("INTEGER", "the roster capacity")
            self.expect(")")
            node = Node("RosterType", cap.lexeme, tok=t, children=[elem])
        elif t.type == "DATA_TYPE" and t.lexeme not in ("enum", "struct"):
            self.advance()
            node = Node("Type", t.lexeme, tok=t)
        elif t.type == "IDENTIFIER":
            self.advance()
            node = Node("Type", t.lexeme, tok=t)
        else:
            self.fail("expected a type")
        while self.at("["):
            self.advance()
            size = ""
            if self.cur.type == "INTEGER":
                size = self.advance().lexeme
            self.expect("]")
            node = Node("ArrayType", f"[{size}]", [node])
        return node

    # ---- statements ----------------------------------------------------------
    def parse_block(self):
        t = self.expect("{", "to open the block")
        node = Node("Block", tok=t)
        while not self.at("}") and self.cur.type != "EOF":
            before = self.i
            try:
                node.children.append(self.parse_statement())
            except ParseError as e:
                node.children.append(Node("Error", e.message, tok=e))
                self.sync_statement(before)
                if self.i == before and not self.at("}"):
                    self.advance()
        self.expect("}", "to close the block")
        return node

    def looks_like_decl(self):
        t = self.cur
        if t.type == "DATA_TYPE":
            return t.lexeme not in ("enum", "struct")
        if t.type != "IDENTIFIER":
            return False
        n1 = self.peek(1)
        if n1.type in ("IDENTIFIER", "DATA_LOCATION"):
            return True
        if n1.type == "LBRACKET":
            k = 1
            while self.peek(k).type == "LBRACKET":
                if self.peek(k + 1).type == "RBRACKET":
                    k += 2
                elif self.peek(k + 1).type == "INTEGER" and \
                        self.peek(k + 2).type == "RBRACKET":
                    k += 3
                else:
                    return False
            return self.peek(k).type in ("IDENTIFIER", "DATA_LOCATION")
        return False

    def is_trade_start(self):
        t = self.cur
        if t.type == "TRADINGFUNC" and t.lexeme in TRADE_STARTS | {"accept", "cancel"}:
            return True
        return self.is_kw(t, "uint") and self.peek(1).type == "IDENTIFIER" \
            and self.peek(2).type == "ASSIGN_OP" \
            and self.peek(3).type == "TRADINGFUNC" \
            and self.peek(3).lexeme in TRADE_STARTS

    def parse_statement(self):
        t = self.cur
        if t.type == "DEL_SEMICOL":
            self.advance()
            return Node("EmptyStmt", tok=t)
        if self.is_kw(t, "if"):
            return self.parse_if()
        if self.is_kw(t, "for"):
            return self.parse_for()
        if self.is_kw(t, "while"):
            return self.parse_while()
        if self.is_trade_start():
            return self.parse_trade()
        if t.type == "LPAREN" and (
                self.peek().type == "DATA_TYPE" or
                (self.peek().type == "IDENTIFIER"
                 and self.peek(2).type == "IDENTIFIER")):
            return self.parse_tuple_decl()
        if self.looks_like_decl():
            return self.parse_decl_stmt()
        return self.parse_simple_stmt()

    def parse_body(self):
        """Body = Block | SimpleStmt"""
        if self.at("{"):
            return self.parse_block()
        return self.parse_simple_stmt()

    def parse_simple_stmt(self):
        t = self.cur
        if self.is_kw(t, "return"):
            self.advance()
            node = Node("ReturnStmt", tok=t)
            if not self.at(";"):
                node.children.append(self.parse_expression())
            self.expect(";", "after return")
            return node
        if self.is_kw(t, "emit") or self.is_kw(t, "revert"):
            self.advance()
            name = self.expect_type("IDENTIFIER", f"a name after '{t.lexeme}'")
            self.expect("(", f"after '{name.lexeme}'")
            args = self.parse_args_until_paren()
            self.expect(";", f"after {t.lexeme}")
            return Node("EmitStmt" if t.lexeme == "emit" else "RevertStmt",
                        name.lexeme, tok=t, children=[args])
        if self.is_kw(t, "require"):
            self.advance()
            self.expect("(", "after 'require'")
            cond = self.parse_expression()
            self.expect(",", "before the require message")
            msg = self.expect_type("STRING_LITERAL", "a string message")
            self.expect(")")
            self.expect(";", "after require")
            return Node("RequireStmt", tok=t, children=[
                Node("Condition", children=[cond]), Node("Message", msg.lexeme)])
        if self.is_trade_start():
            return self.parse_trade()
        expr = self.parse_assign_expr()
        self.expect(";", "after the statement")
        if expr.label == "Assign":
            return Node("AssignStmt", tok=t, children=[expr])
        return Node("ExprStmt", tok=t, children=[expr])

    def parse_assign_expr(self):
        lhs = self.parse_expression()
        if self.cur.type in ASSIGN_OPS:
            if lhs.label not in ("Identifier", "Index", "Member"):
                self.fail("the left side of an assignment must be a variable, "
                          "index or member")
            op = self.advance()
            if op.type == "ASSIGN_OP" and self.is_kw(self.cur, "copy"):
                c = self.advance()
                rhs = Node("Copy", tok=c, children=[self.parse_expression()])
            else:
                rhs = self.parse_assign_expr()
            return Node("Assign", op.lexeme, tok=op, children=[lhs, rhs])
        return lhs

    def parse_decl_stmt(self):
        t = self.cur
        vtype = self.parse_type()
        node = Node("DeclStmt", tok=t, children=[vtype])
        if self.cur.type == "DATA_LOCATION":
            node.children.append(Node("Location", self.advance().lexeme))
        while True:
            name = self.expect_type("IDENTIFIER", "a variable name")
            decl = Node("Declarator", name.lexeme, tok=name)
            if self.at("="):
                self.advance()
                if self.is_kw(self.cur, "copy"):
                    c = self.advance()
                    decl.children.append(Node("Copy", tok=c, children=[
                        self.parse_expression()]))
                else:
                    decl.children.append(self.parse_expression())
            node.children.append(decl)
            if not self.at(","):
                break
            self.advance()
        self.expect(";", "after the declaration")
        return node

    def parse_tuple_decl(self):
        t = self.advance()                       # (
        node = Node("TupleDeclStmt", tok=t)
        while True:
            vtype = self.parse_type()
            name = self.expect_type("IDENTIFIER", "a variable name")
            node.children.append(Node("TupleVar", name.lexeme, [vtype]))
            if not self.at(","):
                break
            self.advance()
        self.expect(")")
        self.expect("=", "after the tuple")
        node.children.append(
            Node("Initializer", children=[self.parse_expression()]))
        self.expect(";", "after the declaration")
        return node

    def parse_if(self):
        t = self.advance()
        self.expect("(", "after 'if'")
        cond = self.parse_expression()
        self.expect(")", "after the condition")
        node = Node("IfStmt", tok=t, children=[
            Node("Condition", children=[cond]),
            Node("Then", children=[self.parse_body()])])
        if self.is_kw(self.cur, "else"):
            self.advance()
            if self.is_kw(self.cur, "if"):
                other = self.parse_if()
            else:
                other = self.parse_body()
            node.children.append(Node("Else", children=[other]))
        return node

    def parse_while(self):
        t = self.advance()
        self.expect("(", "after 'while'")
        cond = self.parse_expression()
        self.expect(")", "after the condition")
        return Node("WhileStmt", tok=t, children=[
            Node("Condition", children=[cond]),
            Node("Body", children=[self.parse_body()])])

    def parse_for(self):
        t = self.advance()
        self.expect("(", "after 'for'")
        node = Node("ForStmt", tok=t)
        init = Node("Init")
        if not self.at(";"):
            if self.looks_like_decl():
                vtype = self.parse_type()
                name = self.expect_type("IDENTIFIER", "a variable name")
                self.expect("=", "in the for initializer")
                init.children = [Node("Declarator", name.lexeme,
                                      [vtype, self.parse_expression()])]
            else:
                init.children = [self.parse_assign_expr()]
        self.expect(";", "after the for initializer")
        cond = Node("Condition")
        if not self.at(";"):
            cond.children = [self.parse_expression()]
        self.expect(";", "after the for condition")
        upd = Node("Update")
        if not self.at(")"):
            upd.children = [self.parse_assign_expr()]
        self.expect(")", "after the for header")
        node.children = [init, cond, upd, Node(
            "Body", children=[self.parse_body()])]
        return node

    # ---- trading statements ------------------------------------------------
    def parse_trade(self):
        t = self.cur
        target = None
        if self.is_kw(t, "uint"):
            self.advance()
            target = self.advance().lexeme
            self.advance()                       # =
            t = self.cur
        kind = t.lexeme
        if kind == "order":
            node = self.parse_order()
        elif kind in ("offer", "swap"):
            self.advance()
            self.expect("(", f"after '{kind}'")
            node = Node("OfferStmt" if kind == "offer" else "SwapStmt", tok=t,
                        children=self.parse_trade_args())
            self.expect(")", "to close the arguments")
            self.expect(";", f"after {kind}")
        elif kind == "accept":
            node = self.parse_accept()
        else:                                    # cancel
            self.advance()
            self.expect("(", "after 'cancel'")
            ident = self.parse_expression()
            self.expect(")")
            self.expect(";", "after cancel")
            node = Node("CancelStmt", tok=t, children=[ident])
        if target:
            node.text = f"id -> {target}"
        return node

    def parse_trade_args(self):
        kids = []
        for label in ("Buyer", "Seller"):
            kids.append(Node(label, children=[self.parse_expression()]))
            self.expect(",", f"after the {label.lower()}")
        kids.append(Node("GiveAsset", self.expect_type(
            "IDENTIFIER", "an asset symbol").lexeme))
        self.expect(",", "after the asset")
        kids.append(Node("GiveAmount", children=[self.parse_expression()]))
        self.expect(",", "after the amount")
        kids.append(Node("TakeAsset", self.expect_type(
            "IDENTIFIER", "an asset symbol").lexeme))
        self.expect(",", "and an amount (offer/swap need: buyer, seller, "
                         "asset, amount, asset, amount)")
        kids.append(Node("TakeAmount", children=[self.parse_expression()]))
        if self.at(","):
            self.advance()
            kids.append(self.parse_timeout())
        return kids

    def parse_timeout(self):
        t = self.cur
        if not (t.type == "TRADINGFUNC" and t.lexeme == "timeout"):
            self.fail("expected 'timeout(...)'")
        self.advance()
        self.expect("(", "after 'timeout'")
        d = self.expect_type(
            "DURATION", "a duration such as 30s, 5m, 1h or 7d")
        self.expect(")")
        return Node("Timeout", d.lexeme, tok=t)

    def parse_order(self):
        t = self.advance()                       # order
        if not (self.cur.type == "CONTEXT_KEYWORD" and self.cur.lexeme == "buy"):
            self.fail("expected 'buy' after 'order'")
        self.advance()
        asset = self.expect_type("IDENTIFIER", "an asset symbol")
        node = Node("OrderStmt", tok=t, children=[Node("Asset", asset.lexeme)])
        self.expect("{", "to open the order")
        self.expect_word("amount")
        self.expect(":", "after 'amount'")
        node.children.append(
            Node("Amount", children=[self.parse_expression()]))
        self.expect(";", "after the amount")
        self.expect_word("price")
        self.expect(":", "after 'price'")
        node.children.append(Node("Price", children=[self.parse_expression()]))
        self.expect(";", "after the price")
        if self.cur.type == "IDENTIFIER" and self.cur.lexeme == "expiry":
            self.advance()
            self.expect(":", "after 'expiry'")
            node.children.append(
                Node("Expiry", children=[self.parse_timeout()]))
            self.expect(";", "after the expiry")
        self.expect("}", "to close the order")
        return node

    def parse_accept(self):
        t = self.advance()
        self.expect("(", "after 'accept'")
        node = Node("AcceptStmt", tok=t)
        if self.cur.type == "TRADINGFUNC" and self.cur.lexeme == "refund":
            self.advance()
            node.label = "AcceptRefund"
            if self.at(","):
                self.advance()
                node.text = self.expect_type(
                    "IDENTIFIER", "an asset symbol").lexeme
        else:
            node.children.append(
                Node("Id", children=[self.parse_expression()]))
            if self.at(","):
                self.advance()
                if not (self.cur.type == "CONTEXT_KEYWORD"
                        and self.cur.lexeme == "partial"):
                    self.fail("expected 'partial'")
                self.advance()
                self.expect(",", "after 'partial'")
                node.label = "AcceptPartial"
                node.children.append(Node("Asset", self.expect_type(
                    "IDENTIFIER", "an asset symbol").lexeme))
                self.expect(",", "after the asset")
                node.children.append(
                    Node("Amount", children=[self.parse_expression()]))
        self.expect(")", "to close accept")
        self.expect(";", "after accept")
        return node

    # ---- expressions ---------------------------------------------------------
    def parse_expression(self, level=0):
        if level == len(BIN_LEVELS):
            return self.parse_pow()
        left = self.parse_expression(level + 1)
        while self.cur.type in BIN_LEVELS[level]:
            op = self.advance()
            right = self.parse_expression(level + 1)
            left = Node("BinaryOp", op.lexeme, [left, right], op)
        return left

    def parse_pow(self):
        left = self.parse_unary()
        if self.cur.type == "ARITH_EXPO":
            op = self.advance()
            right = self.parse_pow()             # right-associative
            return Node("BinaryOp", op.lexeme, [left, right], op)
        return left

    def parse_unary(self):
        if self.cur.type in PREFIX_OPS:
            op = self.advance()
            return Node("UnaryOp", op.lexeme, [self.parse_unary()], op)
        e = self.parse_access()
        if self.cur.type in ("UNARY_INC", "UNARY_DEC"):
            op = self.advance()
            return Node("PostfixOp", op.lexeme, [e], op)
        return e

    def parse_access(self):
        e = self.parse_primary()
        while True:
            if self.at("["):
                t = self.advance()
                idx = self.parse_expression()
                self.expect("]", "to close the index")
                e = Node("Index", tok=t, children=[e, idx])
            elif self.at("."):
                self.advance()
                name = self.expect_type(
                    "IDENTIFIER", "a member name after '.'")
                e = Node("Member", name.lexeme, [e], name)
            elif self.at("("):
                t = self.advance()
                e = Node("Call", tok=t, children=[
                         e, self.parse_args_until_paren()])
            else:
                return e

    def parse_args_until_paren(self):
        """Arguments after '(' up to and including ')'."""
        args = Node("Args")
        if not self.at(")"):
            args.children.append(self.parse_expression())
            while self.at(","):
                self.advance()
                args.children.append(self.parse_expression())
        self.expect(")", "to close the arguments")
        return args

    def parse_primary(self):
        t = self.cur
        if t.type in LITERALS:
            self.advance()
            return Node(LITERALS[t.type], t.lexeme, tok=t)
        if t.type == "IDENTIFIER":
            self.advance()
            return Node("Identifier", t.lexeme, tok=t)
        if t.type == "GLOBAL":
            self.advance()
            if t.lexeme == "msg":
                self.expect(".", "after 'msg'")
                if self.cur.type == "GLOBAL" and self.cur.lexeme in ("sender", "value"):
                    return Node("ContextRef", f"msg.{self.advance().lexeme}", tok=t)
                self.fail("expected 'sender' or 'value' after 'msg.'")
            if t.lexeme == "block":
                self.expect(".", "after 'block'")
                name = self.expect_type(
                    "IDENTIFIER", "a block member such as timestamp")
                return Node("ContextRef", f"block.{name.lexeme}", tok=t)
            return Node("ContextRef", t.lexeme, tok=t)
        if t.type == "LPAREN":
            self.advance()
            e = self.parse_expression()
            self.expect(")", "to close the parenthesis")
            return Node("Group", tok=t, children=[e])
        if self.is_kw(t, "new"):
            self.advance()
            ty = self.parse_type()
            self.expect("(", "after the type in 'new'")
            return Node("NewExpr", tok=t, children=[ty, self.parse_args_until_paren()])
        self.fail("expected an expression")


# --------------------------------------------------------------------------
# Public entry point
# --------------------------------------------------------------------------

def _prune_errors(node, keep):
    """Remove every Error node from the tree except the one at keep.

    keep is the (line, col) of the syntax error being shown, or None when the
    error being shown is a lexical one (lexical errors have no tree node). A
    syntax error right next to a bad token is not reported on its own, but its
    Error node is still in the tree, so it has to go too.
    """
    kept = []
    for child in node.children:
        if child.label == "Error" and (child.line, child.col) != keep:
            continue
        _prune_errors(child, keep)
        kept.append(child)
    node.children = kept


def analyze(src, first_error_only=False):
    """Run the lexer and the parser. Returns a ParseResult.

    With first_error_only=True only the earliest problem in the source
    (lexical and syntax errors compared by position) is reported, and the
    Error nodes of all the others are removed from the tree. Fix it, analyze
    again, and the next one appears. result.hidden_errors says how many were
    held back.
    """
    tokens, lex_errors, _segs, lc = tokenize(src)
    line, col = lc(len(src))
    parser = Parser(tokens, Token("EOF", "", line, col))
    tree = parser.parse_program()

    diags = [Diagnostic(e.line, e.col, max(1, len(e.lexeme)), e.message,
                        "error", "lexical") for e in lex_errors]
    diags += parser.errors
    diags.sort(key=lambda d: (d.line, d.col))

    hidden = 0
    if first_error_only and len(diags) > 1:
        hidden = len(diags) - 1
        diags = diags[:1]
    if first_error_only:
        shown = diags[0] if diags else None
        keep = (shown.line, shown.col) if shown and shown.source == "syntax" \
            else None
        _prune_errors(tree, keep)
    return ParseResult(tokens, tree, diags, _segs, lc, hidden)


def format_problems(diags):
    if not diags:
        return ["No problems found."]
    out = [f"{'Line:Col':<9} | {'Type':<8} | Message",
           f"{'-' * 9}-+-{'-' * 8}-+-{'-' * 40}"]
    for d in diags:
        out.append(f"{f'{d.line}:{d.col}':<9} | {d.source:<8} | {d.message}")
    return out


def main():
    ap = argparse.ArgumentParser(description="Solb syntax analyzer")
    ap.add_argument("source", help="Solb source file (.solb)")
    ap.add_argument("-o", "--output", default="PARSE TREE.txt",
                    help="where to save the report (default: PARSE TREE.txt)")
    ap.add_argument("--json", action="store_true",
                    help="print the problems as JSON instead of text")
    args = ap.parse_args()

    if not os.path.isfile(args.source):
        print(f"Cannot open input file '{args.source}'.", file=sys.stderr)
        return 1
    with open(args.source, encoding="utf-8") as f:
        src = f.read()

    result = analyze(src)
    if args.json:
        print(json.dumps(result.problems_as_dicts(), indent=2))
        return 1 if result.diagnostics else 0

    tree_text = render_tree(result.tree)
    problems = format_problems(result.diagnostics)
    report = ["PARSE TREE", tree_text, "", "PROBLEMS"] + problems
    with open(args.output, "w", encoding="utf-8") as f:
        f.write("\n".join(report) + "\n")

    print(tree_text)
    print("\nPROBLEMS")
    print("\n".join(problems))
    n = len(result.diagnostics)
    print(f"\n{n} problem(s). Report written to {args.output}.")
    return 1 if n else 0


if __name__ == "__main__":
    sys.exit(main())
