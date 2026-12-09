"""
Solb lexical analyzer.

Usage:
    python lexer.py program.solb
    python lexer.py program.solb -o my_symbol_table.txt

Prints the symbol table (Lexeme | Token) and any lexical errors to the terminal.
Saves the symbol table and the character-by-character DFA transitions to
"SYMBOL TABLE.txt" (or the -o path). Exits with status 1 if any lexical errors were found.
"""

import argparse
import bisect
import os
import sys
from dataclasses import dataclass

# --------------------------------------------------------------------------
# Language definition
# --------------------------------------------------------------------------

KEYWORDS = {}
CATEGORY = {}


def _add(category, prefix, words):
    for w in words.split():
        tok = f"{prefix}_{w}"
        KEYWORDS[w] = tok
        CATEGORY[tok] = category


_add("DATA_TYPE", "DT",
     "uint uint8 uint16 uint32 uint64 uint128 uint256 "
     "int int8 int16 int32 int64 int128 int256 "
     "bool address string bytes asset enum struct deci "
     "mapping ledger roster")

_add("KEYWORD", "KW",
     "contract constructor def if else for while return "
     "import new event error emit require void copy revert indexed")

_add("ACCESS_SPECIFIER", "AS",
     "external internal private public")

_add("MUTABILITY", "MUT",
     "pure view payable")

_add("DATA_LOCATION", "LOC",
     "storage memory calldata")

# Noise words (paper Section 6): the long form is the same token as the
# shorthand, so define == def, boolean == bool, construct == constructor and
# str == string. The lexeme column still shows what was actually written.
NOISE_WORDS = {"define": "def", "boolean": "bool",
               "construct": "constructor", "str": "string"}
for _long, _short in NOISE_WORDS.items():
    KEYWORDS[_long] = KEYWORDS[_short]

_add("TRADINGFUNC", "TF",
     "offer accept order swap batch refund timeout cancel")

_add("ASSET_BINDER", "AB",
     "erc20")

_add("CONTEXT_KEYWORD", "CK",
     "partial buy gascontext bytecodecontext")

# partial / buy are only keywords in their valid position (see tokenize()).
CONTEXTUAL = {"partial", "buy"}

_add("GLOBAL", "GL",
     "msg block sender value")

_add("BOOL_LITERAL", "BL",
     "true false")

# Longest match first: 3-char, then 2-char, then 1-char operators.
OPS3 = {"<<=": "ASSIGN_SHL", ">>=": "ASSIGN_SHR"}

OPS2 = {
    "+=": "ASSIGN_ADD", "-=": "ASSIGN_SUB", "*=": "ASSIGN_MUL", "/=": "ASSIGN_DIV",
    "%=": "ASSIGN_MOD", "&=": "ASSIGN_AND", "|=": "ASSIGN_OR",
    "^=": "ASSIGN_XOR",
    "**": "ARITH_EXPO",
    "++": "UNARY_INC", "--": "UNARY_DEC",
    "<<": "BIT_SHL", ">>": "BIT_SHR",
    "&&": "LOGIC_AND", "||": "LOGIC_OR",
    "==": "REL_EQUAL", "!=": "REL_NOT_EQUAL",
    "<=": "REL_LESS_EQUAL", ">=": "REL_GREATER_EQUAL",
    "=>": "ARROW",
}

OPS1 = {
    "=": "ASSIGN_OP",
    "+": "ARITH_ADD", "-": "ARITH_SUB", "*": "ARITH_MUL", "/": "ARITH_DIV",
    "%": "ARITH_MOD",
    "!": "LOGIC_NOT",
    "&": "BIT_AND", "|": "BIT_OR", "^": "BIT_XOR", "~": "BIT_NOT",
    "<": "REL_LESS", ">": "REL_GREATER",
    ";": "DEL_SEMICOL", ",": "DEL_COMMA", ".": "DEL_DOT", ":": "DEL_COLON",
    "(": "LPAREN", ")": "RPAREN",
    "{": "LBRACE", "}": "RBRACE",
    "[": "LBRACKET", "]": "RBRACKET"
}

ALPHA = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ")
DIGITS = set("0123456789")
HEXDIGITS = DIGITS | set("abcdefABCDEF")
UPPER = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ")
LOWER = set("abcdefghijklmnopqrstuvwxyz")
# space, tab, CR, LF included
SCHAR = set("+-=*/%|~^_;:.,[]{}()!\"'<>&\\ \t\r\n")
STRING_BASE = ALPHA | DIGITS | (
    SCHAR - {"\r", "\n"})  # a string cannot span lines
WHITESPACE = set(" \t\r\n")


@dataclass
class Token:
    type: str
    lexeme: str
    line: int
    col: int


@dataclass
class LexError:
    lexeme: str
    line: int
    col: int
    message: str


# --------------------------------------------------------------------------
# DFA states
# --------------------------------------------------------------------------
# Fixed states for the hand-built machines. The keyword and operator machines
# are tries: every prefix of a keyword/operator gets its own state, numbered
# from FIRST_TRIE_STATE upward in the order the words appear in the tables.
START = 1
ID = 2
INT = 3
DEC_DOT = 4
DEC = 5
HEX_X = 6
HEX = 7
DUR = 8
ASSET_SP = 9
ASSET_SYM = 10
STR = 11
STR_ESC = 12
STR_END = 13
LC = 14
BC = 15
BC_STAR = 16
BC_END = 17
UNDERSCORE_ST = 18
ERR = 19
FIRST_TRIE_STATE = 20

TRANSITION = {}   # (state, char) -> state, for the keyword + operator tries


def _build_tries():
    nxt = FIRST_TRIE_STATE
    words = list(KEYWORDS) + list(OPS3) + list(OPS2) + list(OPS1)
    for w in words:
        state = START
        for ch in w:
            if (state, ch) not in TRANSITION:
                TRANSITION[(state, ch)] = nxt
                nxt += 1
            state = TRANSITION[(state, ch)]


_build_tries()

# --------------------------------------------------------------------------
# Scanner
# --------------------------------------------------------------------------


def _is_partial_position(tokens):
    """True if the next word is the 2nd argument of accept( ... )."""
    if not tokens or tokens[-1].lexeme != ",":
        return False
    depth = commas = 0
    for k in range(len(tokens) - 1, -1, -1):
        lx = tokens[k].lexeme
        if lx == ")":
            depth += 1
        elif lx == "(":
            if depth == 0:
                return (k > 0 and tokens[k - 1].lexeme == "accept"
                        and tokens[k - 1].type == KEYWORDS["accept"]
                        and commas == 1)
            depth -= 1
        elif lx == "," and depth == 0:
            commas += 1
    return False


def tokenize(src):
    """Return (tokens, errors) for the source text."""
    tokens, errors, segs = [], [], []
    n = len(src)

    # Precompute line starts so any offset can be turned into line/column.
    line_starts = [0] + [i + 1 for i, ch in enumerate(src) if ch == "\n"]

    def lc(i):
        ln = bisect.bisect_right(line_starts, i) - 1
        return ln + 1, i - line_starts[ln] + 1

    def emit(tok_type, start, end, kind):
        ln, col = lc(start)
        tokens.append(Token(tok_type, src[start:end], ln, col))
        segs.append((kind, start, end, tok_type, None))

    def error(start, end, message, kind, trace_end=None):
        ln, col = lc(start)
        errors.append(LexError(src[start:end], ln, col, message))
        # Invalid text is also kept in the token stream (and symbol table) so
        # the parser knows where it sits and can skip it without a second error.
        tokens.append(Token("INVALID", src[start:end], ln, col))
        segs.append((kind, start, trace_end or end, None, message))

    def is_word_char(ch):
        return ch in ALPHA or ch in DIGITS or ch == "_"

    def boundary(k):
        """True if position k is not the middle of a word."""
        return k >= n or not is_word_char(src[k])

    def word_end(k):
        while k < n and is_word_char(src[k]):
            k += 1
        return k

    i = 0
    while i < n:
        c = src[i]

        # ---- whitespace -------------------------------------------------
        if c in WHITESPACE:
            i += 1
            continue

        # ---- comments ---------------------------------------------------
        if src.startswith("//", i):
            j = src.find("\n", i)
            j = n if j == -1 else j
            segs.append(("comment", i, j, "LINE_COMMENT", None))
            i = j
            continue
        if src.startswith("/*", i):
            j = src.find("*/", i + 2)
            if j == -1:
                error(i, min(i + 2, n), "unterminated multi-line comment",
                      "comment", trace_end=n)
                i = n
            else:
                segs.append(("comment", i, j + 2, "BLOCK_COMMENT", None))
                i = j + 2
            continue

        # ---- identifiers / keywords -------------------------------------
        if c in ALPHA:
            j = word_end(i)
            word = src[i:j]
            tok_type = KEYWORDS.get(word, "IDENTIFIER")
            if word in CONTEXTUAL:
                if word == "buy":
                    valid = bool(tokens) and tokens[-1].lexeme == "order" \
                        and tokens[-1].type == KEYWORDS["order"]
                else:  # partial
                    valid = _is_partial_position(tokens)
                tok_type = KEYWORDS[word] if valid else "IDENTIFIER"
            emit(tok_type, i, j, "word")
            i = j
            continue

        # Identifiers must start with a letter
        if c == "_":
            j = word_end(i)
            error(i, j, "identifier cannot start with an underscore", "underscore")
            i = j
            continue

        # ---- numbers ----------------------------------------------------
        if c in DIGITS:
            # Hex literal: 0x HexDigits+
            if c == "0" and i + 1 < n and src[i + 1] == "x":
                j = i + 2
                while j < n and src[j] in HEXDIGITS:
                    j += 1
                if j == i + 2 or not boundary(j):
                    j = word_end(i)
                    error(i, j, "malformed hexadecimal literal", "number")
                else:
                    emit("HEX_LITERAL", i, j, "number")
                i = j
                continue

            j = i
            while j < n and src[j] in DIGITS:
                j += 1
            is_decimal = False
            if j + 1 < n and src[j] == "." and src[j + 1] in DIGITS:
                is_decimal = True
                j += 1
                while j < n and src[j] in DIGITS:
                    j += 1

            # Duration: Integer followed directly by s | m | h | d
            if not is_decimal and j < n and src[j] in "smhd" and boundary(j + 1):
                emit("DURATION", i, j + 1, "number")
                i = j + 1
                continue

            # AssetLiteral: (Integer | Decimal) <space> AssetSymbol. At least one
            # space/tab is required between them (0.05 USDC valid, 5ETH is not);
            # AssetSymbol = Upper+.
            k = j
            while k < n and src[k] in " \t":
                k += 1
            m = k
            while m < n and src[m] in UPPER:
                m += 1
            if k > j and m > k and boundary(m):
                emit("ASSET_LITERAL", i, m, "number")
                i = m
                continue

            if is_decimal:
                if j < n and is_word_char(src[j]):
                    j = word_end(j)
                    error(i, j, "malformed number: a decimal cannot be followed "
                                "by letters (durations must be whole numbers, "
                                "e.g. 30s)", "number")
                else:
                    emit("DECIMAL_LITERAL", i, j, "number")
                i = j
            elif j < n and is_word_char(src[j]):
                j = word_end(i)
                error(i, j, "malformed number", "number")
                i = j
            else:
                emit("INTEGER", i, j, "number")
                i = j
            continue

        # ---- string literal ("..." or '...') ----------------------------
        if c in "\"'":
            quote = c
            allowed = STRING_BASE - {quote, "\\"}
            j = i + 1
            bad_escape = bad_char = None
            closed = False
            while j < n and src[j] != "\n":
                ch = src[j]
                if ch == quote:
                    closed = True
                    break
                if ch == "\\":
                    nxt = src[j + 1] if j + 1 < n else ""
                    if nxt in (quote, "\\", "n") and nxt != "":
                        j += 2
                        continue
                    if bad_escape is None:
                        bad_escape = j
                    j += 1 if nxt in ("", "\n") else 2
                    continue
                if ch not in allowed and bad_char is None:
                    bad_char = j
                j += 1
            j = min(j, n)
            if not closed:
                error(i, j, "unterminated string literal", "string")
                i = j
            elif bad_escape is not None:
                error(i, j + 1, f"invalid escape sequence in string "
                                f"(allowed: \\{quote} \\\\ \\n)", "string")
                i = j + 1
            elif bad_char is not None:
                error(i, j + 1, "character not allowed in string literal",
                      "string")
                i = j + 1
            else:
                emit("STRING_LITERAL", i, j + 1, "string")
                i = j + 1
            continue

        # ---- operators and delimiters (longest match) ---------------------
        three, two = src[i:i + 3], src[i:i + 2]
        if three in OPS3:
            emit(OPS3[three], i, i + 3, "op")
            i += 3
        elif two in OPS2 and i + 2 < n and src[i + 2] == two[1]:
            # A 2-char operator followed by a repeat of its last character
            # (===, !==, +++, ---, &&&, |||, ***, ...). Read the whole run as
            # ONE lexeme instead of splitting it into '==' and '='.
            j = i + 3
            while j < n and src[j] == two[1]:
                j += 1
            error(i, j, f"invalid operator '{src[i:j]}' "
                        f"(no such operator in Solb)", "op")
            i = j
        elif two in OPS2:
            emit(OPS2[two], i, i + 2, "op")
            i += 2
        elif c in OPS1:
            emit(OPS1[c], i, i + 1, "op")
            i += 1
        else:
            error(i, i + 1, "invalid character", "invalid")
            i += 1

    return tokens, errors, segs, lc


# --------------------------------------------------------------------------
# DFA trace (character-by-character scan and transitions)
# --------------------------------------------------------------------------

def _num_step(state, ch, prefix):
    if state == START and ch in DIGITS:
        return INT
    if state == INT:
        if ch in DIGITS:
            return INT
        if ch == ".":
            return DEC_DOT
        if ch == "x" and prefix == "0":
            return HEX_X
        if ch in "smhd":
            return DUR
        if ch in " \t":
            return ASSET_SP
    if state == DEC_DOT and ch in DIGITS:
        return DEC
    if state == DEC:
        if ch in DIGITS:
            return DEC
        if ch in " \t":
            return ASSET_SP
    if state in (HEX_X, HEX) and ch in HEXDIGITS:
        return HEX
    if state == ASSET_SP:
        if ch in " \t":
            return ASSET_SP
        if ch in UPPER:
            return ASSET_SYM
    if state == ASSET_SYM and ch in UPPER:
        return ASSET_SYM
    return ERR


def _str_step(state, ch, prefix):
    q = prefix[0] if prefix else ch
    if state == START and ch in ('"', "'"):
        return STR
    if state == STR:
        if ch == "\\":
            return STR_ESC
        if ch == q:
            return STR_END
        return STR if (ch in STRING_BASE and ch != q) else ERR
    if state == STR_ESC and ch in (q, "\\", "n"):
        return STR
    return ERR


def _comment_step(state, ch):
    slash = TRANSITION[(START, "/")]
    if state == START and ch == "/":
        return slash
    if state == slash:
        return LC if ch == "/" else BC if ch == "*" else ERR
    if state == LC:
        return LC
    if state == BC:
        return BC_STAR if ch == "*" else BC
    if state == BC_STAR:
        return BC_END if ch == "/" else BC_STAR if ch == "*" else BC
    return ERR


def _step(kind, state, ch, prefix):
    if state == ERR:
        return ERR
    if kind == "word":
        if state != ID and (state, ch) in TRANSITION:
            return TRANSITION[(state, ch)]
        return ID
    if kind == "op":
        return TRANSITION.get((state, ch), ERR)
    if kind == "number":
        return _num_step(state, ch, prefix)
    if kind == "string":
        return _str_step(state, ch, prefix)
    if kind == "comment":
        return _comment_step(state, ch)
    if kind == "underscore":
        return UNDERSCORE_ST if (state == START and ch == "_") or \
            (state == UNDERSCORE_ST and (ch in ALPHA or ch in DIGITS or ch == "_")) \
            else ERR
    return ERR  # "invalid"


def _char_class(ch):
    """Class names follow the paper's character set (Section 1)."""
    if ch in UPPER:
        return "Upper"
    if ch in LOWER:
        return "Lower"
    if ch in DIGITS:
        return "Digits"
    if ch in SCHAR:
        return "SChar"
    return "INVALID"


def _show(text, limit=60):
    text = text.replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")
    return text if len(text) <= limit else text[:limit] + "..."


def build_trace(src, segs, lc):
    """Character-by-character SCAN / DFA lines for every lexeme."""
    out = []
    for kind, start, end, tok_type, msg in segs:
        state = START
        for idx in range(start, end):
            ch = src[idx]
            nxt = _step(kind, state, ch, src[start:idx])
            if kind == "comment" and idx - start >= 2 and nxt != ERR:
                cls = "Char"      # comment body: the machine's Char loop
            else:
                cls = _char_class(ch)
            ln, col = lc(idx)
            shown = _show(ch)
            out.append(f"SCAN | Line {ln}, Column {col} | Character: "
                       f"[{shown}] | Class: {cls}")
            out.append(f"DFA | Line {ln}, Column {col} | "
                       f"q{state} --[{shown}]--> q{nxt}")
            state = nxt

        if kind == "word" and tok_type == "IDENTIFIER" and state != ID:
            ln, col = lc(end)
            out.append(f"DFA | Line {ln}, Column {col} | "
                       f"q{state} --[end of word]--> q{ID}")
            state = ID
        lexeme = _show(src[start:end])
        if msg is None:
            out.append(f"ACCEPT | [{lexeme}] | State: q{state} | "
                       f"Token: {tok_type}")
        else:
            out.append(f"REJECT | [{lexeme}] | State: q{state} | "
                       f"No accepting token ({msg})")
    return out


# --------------------------------------------------------------------------
# Symbol table insertions and rendering
# --------------------------------------------------------------------------

def build_symbol_table(tokens):
    """Unique (lexeme, token) rows in order of first appearance."""
    seen = {}
    for t in tokens:
        seen.setdefault((t.lexeme, t.type), None)
    return list(seen)


INVALID_TOKEN = "INVALID_TOKEN"


def render_symbol_table(tokens, errors):
    # Every occurrence is listed, in source order. Lexical errors stay in the
    # table too, labelled INVALID_TOKEN, at the position where they occurred.
    # (Invalid text is already in the token stream with type INVALID.)
    entries = [(t.line, t.col, t.lexeme,
                INVALID_TOKEN if t.type == "INVALID" else t.type)
               for t in tokens]
    entries.sort(key=lambda e: (e[0], e[1]))
    rows = [(lex, tok) for _, _, lex, tok in entries]
    width = max([len("Lexeme")] + [len(lex) for lex, _ in rows])
    out = [f"{'Lexeme':<{width}} | Token",
           f"{'-' * width}-+-{'-' * 18}"]
    out += [f"{lex:<{width}} | {tok}" for lex, tok in rows]
    return out, len(rows)


def main():
    ap = argparse.ArgumentParser(description="Solb lexical analyzer")
    ap.add_argument("source", help="Solb source file (.solb)")
    ap.add_argument("-o", "--output", default="SYMBOL TABLE.txt",
                    help="where to save the report (default: SYMBOL TABLE.txt)")
    args = ap.parse_args()

    if not args.source.lower().endswith(".solb"):
        print("Warning: input does not use the .solb extension.",
              file=sys.stderr)
    if not os.path.isfile(args.source):
        print(f"Cannot open input file '{args.source}'.", file=sys.stderr)
        return 1

    with open(args.source, encoding="utf-8") as f:
        src = f.read()

    tokens, errors, segs, lc = tokenize(src)
    table, unique = render_symbol_table(tokens, errors)

    # Terminal: symbol table + errors.
    print("\n".join(table))
    if errors:
        print("\nLEXICAL ERRORS")
        for e in errors:
            print(
                f"Line {e.line}, Column {e.col}: {e.message} -> [{e.lexeme}]")

    # File: symbol table, then the DFA trace.
    lines = table + [
        "",
        "CHARACTER-BY-CHARACTER SCAN AND DFA TRANSITIONS",
        "ACCEPT rows show the final accepting state and token category.",
        "REJECT rows show lexemes that reached no accepting token state.",
    ] + build_trace(src, segs, lc)
    with open(args.output, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    valid = sum(1 for t in tokens if t.type != "INVALID")
    print(f"\n{valid} valid token(s), {len(errors)} invalid token(s).")
    if errors:
        print(f"Lexical analysis completed with {len(errors)} error(s). "
              f"See {args.output}.", file=sys.stderr)
        return 1
    print(f"Lexical analysis completed successfully. "
          f"Symbol table written to {args.output}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
