/**
 * Küçük, güvenli LaTeX → hesap makinesi ifadesi dönüştürücüsü.
 * Değerlendirme yapmaz; yalnızca CAS ayrıştırıcısının anlayacağı metin üretir.
 */

const GREEK = Object.assign(Object.create(null), {
  alpha: "alpha", beta: "beta", gamma: "gamma", delta: "delta",
  epsilon: "epsilon", varepsilon: "epsilon", zeta: "zeta", eta: "eta",
  theta: "theta", vartheta: "theta", iota: "iota", kappa: "kappa",
  lambda: "lambda", mu: "mu", nu: "nu", xi: "xi", omicron: "omicron",
  pi: "pi", varpi: "pi", rho: "rho", varrho: "rho", sigma: "sigma",
  varsigma: "sigma", tau: "tau", upsilon: "upsilon", phi: "phi",
  varphi: "phi", chi: "chi", psi: "psi", omega: "omega",
  infty: "oo", infin: "oo",
});

const FUNCTIONS = Object.assign(Object.create(null), {
  sin: "sin", cos: "cos", tan: "tan", csc: "csc", sec: "sec", cot: "cot",
  sinh: "sinh", cosh: "cosh", tanh: "tanh", csch: "csch", sech: "sech",
  coth: "coth", arcsin: "asin", arccos: "acos", arctan: "atan",
  asin: "asin", acos: "acos", atan: "atan", ln: "ln", log: "log",
  lg: "log", exp: "exp", abs: "abs", sqrt: "sqrt", min: "min", max: "max",
  gcd: "gcd", lcm: "lcm", gamma: "gamma", beta: "beta",
});

const PLAIN_FUNCTIONS = new Set([
  "sin", "cos", "tan", "csc", "sec", "cot", "sinh", "cosh", "tanh",
  "asin", "acos", "atan", "ln", "log", "exp", "sqrt", "abs", "min", "max",
  "gcd", "lcm",
]);
const BINARY_COMMANDS = new Set(["cdot", "times", "div", "pm", "mp", "oplus", "otimes"]);
const TRANSPARENT = new Set(["displaystyle", "limits", "nolimits", "textstyle", "scriptstyle"]);
const NAME_LIKE = /^[^\W\d][\w]*$/u;

function invalid() {
  const error = new Error("invalid_expression");
  error.code = "invalid_expression";
  throw error;
}

function tokenize(source) {
  const tokens = [];
  let index = 0;
  while (index < source.length) {
    const character = source[index];
    if (/\s/.test(character)) { index += 1; continue; }
    if (character === "\\") {
      index += 1;
      if (index >= source.length) invalid();
      if (/[A-Za-z]/.test(source[index])) {
        const start = index;
        while (index < source.length && /[A-Za-z]/.test(source[index])) index += 1;
        tokens.push({ kind: "cmd", value: source.slice(start, index) });
      } else {
        tokens.push({ kind: "cmd", value: source[index] });
        index += 1;
      }
      continue;
    }
    if (/[0-9]/.test(character) || (character === "." && /[0-9]/.test(source[index + 1] ?? ""))) {
      const start = index;
      let dot = false;
      while (index < source.length && (/[0-9]/.test(source[index]) ||
          (source[index] === "." && !dot))) {
        dot = dot || source[index] === ".";
        index += 1;
      }
      tokens.push({ kind: "num", value: source.slice(start, index) });
      continue;
    }
    if (/[A-Za-z]/.test(character)) {
      const start = index;
      while (index < source.length && /[A-Za-z]/.test(source[index])) index += 1;
      const run = source.slice(start, index);
      if (PLAIN_FUNCTIONS.has(run.toLowerCase())) tokens.push({ kind: "cmd", value: run.toLowerCase() });
      else for (const letter of run) tokens.push({ kind: "char", value: letter });
      continue;
    }
    tokens.push({ kind: "char", value: character });
    index += 1;
  }
  tokens.push({ kind: "eof", value: "" });
  return tokens;
}

class LatexParser {
  constructor(source) {
    this.tokens = tokenize(source);
    this.pos = 0;
    this.barDepth = 0;
  }

  peek() { return this.tokens[this.pos]; }
  next() { return this.tokens[this.pos++]; }
  isChar(value) { const token = this.peek(); return token.kind === "char" && token.value === value; }
  isCmd(value) { const token = this.peek(); return token.kind === "cmd" && token.value === value; }
  expectChar(value) {
    const token = this.next();
    if (token.kind !== "char" || token.value !== value) invalid();
    return token;
  }

  parse() {
    const result = this.parseExpr();
    if (this.peek().kind !== "eof") invalid();
    return result;
  }

  parseExpr() {
    let result = this.parseTerm();
    while (this.peek().kind === "char" && (this.peek().value === "+" || this.peek().value === "-")) {
      const operator = this.next().value;
      result = `(${result}${operator}${this.parseTerm()})`;
    }
    return result;
  }

  startsFactor() {
    const token = this.peek();
    if (token.kind === "num") return true;
    if (token.kind === "char") {
      if (token.value === "|") return this.barDepth === 0;
      return /[A-Za-z]/.test(token.value) || "([{".includes(token.value);
    }
    if (token.kind === "cmd") {
      return !BINARY_COMMANDS.has(token.value) && !["right", "end", "\\", ",", ";", ":", "!"].includes(token.value);
    }
    return false;
  }

  parseTerm() {
    let result = this.parseFactor();
    for (;;) {
      let operator = null;
      if (this.peek().kind === "char" && (this.peek().value === "*" || this.peek().value === "/")) {
        operator = this.next().value;
      } else if (this.isCmd("cdot") || this.isCmd("times") || this.isCmd("oplus") || this.isCmd("otimes")) {
        this.next(); operator = "*";
      } else if (this.isCmd("div")) { this.next(); operator = "/"; }
      else if (this.isCmd("pm")) { this.next(); operator = "+"; }
      else if (this.isCmd("mp")) { this.next(); operator = "-"; }
      else if (this.startsFactor()) operator = "*";
      else break;
      result = `(${result}${operator}${this.parseFactor()})`;
    }
    return result;
  }

  parseFactor() {
    if (this.peek().kind === "char" && (this.peek().value === "+" || this.peek().value === "-")) {
      const operator = this.next().value;
      const operand = this.parseFactor();
      return operator === "-" ? `(-${operand})` : operand;
    }
    return this.parsePower();
  }

  parsePower() {
    let result = this.parsePostfix();
    while (this.peek().kind === "char" && (this.peek().value === "^" || this.peek().value === "_")) {
      const operator = this.next().value;
      if (operator === "^") {
        if (this.isCmd("circ")) { this.next(); result = `(${result}°)`; continue; }
        const exponent = this.parseScriptAtom();
        result = `(${result}**(${exponent}))`;
      } else {
        if (!NAME_LIKE.test(result)) invalid();
        result = `${result}_${this.parseSubscriptText()}`;
      }
    }
    return result;
  }

  parseScriptAtom() {
    let sign = "";
    if (this.peek().kind === "char" && (this.peek().value === "+" || this.peek().value === "-")) {
      sign = this.next().value;
    }
    const atom = this.parseAtom();
    return sign === "-" ? `(-${atom})` : atom;
  }

  parseSubscriptText() {
    if (this.isChar("{")) {
      this.next();
      const parts = [];
      while (!this.isChar("}")) {
        const token = this.next();
        if (token.kind === "eof") invalid();
        if (token.kind === "cmd") parts.push(GREEK[token.value] ?? token.value);
        else if (token.kind === "num" || (token.kind === "char" && /[A-Za-z0-9]/.test(token.value))) parts.push(token.value);
      }
      this.next();
      if (!parts.length) invalid();
      return parts.join("_");
    }
    const token = this.next();
    if (token.kind === "cmd") return GREEK[token.value] ?? token.value;
    if ((token.kind === "num" || token.kind === "char") && token.value) return token.value;
    invalid();
  }

  parsePostfix() {
    let result = this.parseAtom();
    for (;;) {
      if ((this.peek().kind === "char" && (this.peek().value === "!" || this.peek().value === "%")) || this.isCmd("%")) {
        result = `(${result}${this.next().value})`;
      } else return result;
    }
  }

  parseGroupExpr() {
    if (this.isChar("{")) {
      this.next();
      const result = this.parseExpr();
      this.expectChar("}");
      return result;
    }
    return this.parseAtom();
  }

  parseGroupRaw() {
    if (!this.isChar("{")) invalid();
    this.next();
    const parts = [];
    while (!this.isChar("}")) {
      const token = this.next();
      if (token.kind === "eof") invalid();
      parts.push(token.value);
    }
    this.next();
    return parts.join("");
  }

  parseAtom() {
    const token = this.peek();
    if (token.kind === "num") { this.next(); return token.value; }
    if (token.kind === "char") {
      if (/[A-Za-z]/.test(token.value)) { this.next(); return token.value; }
      if ("([{".includes(token.value)) {
        this.next();
        const result = this.parseExpr();
        this.expectChar({ "(": ")", "[": "]", "{": "}" }[token.value]);
        return `(${result})`;
      }
      if (token.value === "|") {
        this.next(); this.barDepth += 1;
        let result;
        try { result = this.parseExpr(); } finally { this.barDepth -= 1; }
        this.expectChar("|");
        return `abs(${result})`;
      }
      invalid();
    }
    if (token.kind !== "cmd") invalid();
    this.next();
    const value = token.value;
    if (value === "left") return this.parseLeft();
    if (["frac", "dfrac", "tfrac"].includes(value)) {
      const numerator = this.parseGroupExpr();
      const denominator = this.parseGroupExpr();
      return `((${numerator})/(${denominator}))`;
    }
    if (value === "sqrt") {
      if (this.isChar("[")) {
        this.next();
        const root = this.parseExpr();
        this.expectChar("]");
        const radicand = this.parseGroupExpr();
        return `((${radicand})**(1/(${root})))`;
      }
      return `sqrt((${this.parseGroupExpr()}))`;
    }
    if (Object.hasOwn(GREEK, value)) return GREEK[value];
    if (Object.hasOwn(FUNCTIONS, value)) return this.parseFunction(FUNCTIONS[value]);
    if (value === "begin") return this.parseEnvironment();
    if (["mathrm", "mathbf", "mathit", "mathbb", "mathcal"].includes(value)) {
      const text = this.parseGroupRaw();
      if (!NAME_LIKE.test(text)) invalid();
      return text;
    }
    if (TRANSPARENT.has(value)) return this.parseAtom();
    invalid();
  }

  parseFunction(name) {
    let base = null;
    if (name === "log" && this.isChar("_")) {
      this.next();
      if (this.isChar("{")) {
        this.next(); base = this.parseExpr(); this.expectChar("}");
      } else base = this.parseAtom();
    }
    let exponent = null;
    if (this.isChar("^")) { this.next(); exponent = this.parseScriptAtom(); }
    let argument;
    if (this.peek().kind === "char" && "([{".includes(this.peek().value)) {
      const open = this.next().value;
      argument = this.parseExpr();
      this.expectChar({ "(": ")", "[": "]", "{": "}" }[open]);
    } else if (this.isCmd("left")) argument = this.parseAtom();
    else argument = this.parsePower();
    let result = base !== null ? `log(${argument},${base})` : `${name}(${argument})`;
    if (exponent !== null) result = `((${result})**(${exponent}))`;
    return result;
  }

  parseLeft() {
    const delimiter = this.next();
    if (delimiter.kind !== "char" || !"([{|.".includes(delimiter.value)) invalid();
    const result = this.parseExpr();
    const right = this.next();
    if (right.kind !== "cmd" || right.value !== "right") invalid();
    this.next(); // kapatma ayracı
    return delimiter.value === "|" ? `abs(${result})` : `(${result})`;
  }

  parseEnvironment() {
    const environment = this.parseGroupRaw();
    if (!["matrix", "pmatrix", "bmatrix", "vmatrix", "Bmatrix"].includes(environment)) invalid();
    const rows = [];
    let row = [];
    for (;;) {
      row.push(this.parseExpr());
      if (this.isChar("&")) { this.next(); continue; }
      rows.push(row); row = [];
      if (this.isCmd("\\")) {
        this.next();
        if (this.isCmd("end")) break;
        continue;
      }
      if (this.isCmd("end")) break;
      invalid();
    }
    this.next(); // \end
    this.parseGroupRaw();
    return `(${rows.map((cells) => `(${cells.join(",")})`).join(",")})`;
  }
}

export function latexToCas(source) {
  if (typeof source !== "string" || !source.trim()) invalid();
  try {
    return new LatexParser(source).parse();
  } catch (error) {
    if (error && error.code === "invalid_expression") throw error;
    invalid();
  }
}
