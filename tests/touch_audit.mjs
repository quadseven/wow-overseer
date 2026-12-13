// Node jsdom-free touch-target audit helper for phone routes (portrait & landscape, pointer: coarse).
// Parses stylesheet rules (evaluating min-width, max-width, pointer, and orientation media queries)
// and rendered HTML markup to report visible interactive targets under 44x44 px on touch.

import fs from "node:fs";
import path from "node:path";

export const MIN_TOUCH_PX = 44;

export const PORTRAIT_TOUCH = { width: 390, height: 844, pointer: "coarse" };
export const LANDSCAPE_TOUCH = { width: 844, height: 390, pointer: "coarse" };
export const DEFAULT_PROFILE = PORTRAIT_TOUCH;

function stripComments(css) {
  return css.replace(/\/\*[\s\S]*?\*\//g, "");
}

function parseDeclarations(body) {
  const decls = {};
  for (const part of body.split(";")) {
    const idx = part.indexOf(":");
    if (idx === -1) continue;
    const prop = part.slice(0, idx).trim().toLowerCase();
    const val = part.slice(idx + 1).replace(/\s*!important\s*$/i, "").trim();
    if (prop) decls[prop] = val;
  }
  return decls;
}

export function evalMediaQuery(header, profile = DEFAULT_PROFILE) {
  const raw = header.replace(/^@media\b/i, "").trim();
  if (!raw) return false;
  const width = profile.width ?? DEFAULT_PROFILE.width;
  const height = profile.height ?? DEFAULT_PROFILE.height;
  const pointer = (profile.pointer ?? DEFAULT_PROFILE.pointer).toLowerCase();

  for (const branch of raw.split(",")) {
    const features = [...branch.matchAll(/\(\s*([a-z-]+)\s*:\s*([^)]+?)\s*\)/gi)];
    if (!features.length) continue;
    let ok = true;
    for (const [, rawFeat, rawVal] of features) {
      const feat = rawFeat.toLowerCase();
      const val = rawVal.trim().toLowerCase();
      if (feat === "min-width") {
        const px = parsePx(val);
        if (px === null || width < px) { ok = false; break; }
      } else if (feat === "max-width") {
        const px = parsePx(val);
        if (px === null || width > px) { ok = false; break; }
      } else if (feat === "pointer") {
        if (pointer !== val) { ok = false; break; }
      } else if (feat === "orientation") {
        const cur = width > height ? "landscape" : "portrait";
        if (cur !== val) { ok = false; break; }
      } else {
        ok = false;
        break;
      }
    }
    if (ok) return true;
  }
  return false;
}

export function parseCssRules(cssText, profile = DEFAULT_PROFILE) {
  const text = stripComments(cssText);
  const rules = [];
  let i = 0;
  while (i < text.length) {
    while (i < text.length && /\s/.test(text[i])) i++;
    if (i >= text.length) break;
    if (text[i] === "@") {
      const brace = text.indexOf("{", i);
      const semi = text.indexOf(";", i);
      if (semi !== -1 && (brace === -1 || semi < brace)) {
        i = semi + 1;
        continue;
      }
      if (brace === -1) break;
      const header = text.slice(i, brace).trim();
      let depth = 1;
      let j = brace + 1;
      while (j < text.length && depth > 0) {
        if (text[j] === "{") depth++;
        else if (text[j] === "}") depth--;
        j++;
      }
      const inner = text.slice(brace + 1, j - 1);
      if (/^@media\b/i.test(header) && evalMediaQuery(header, profile)) {
        const isCoarse = /\(\s*pointer:\s*coarse\s*\)/i.test(header);
        for (const r of parseCssRules(inner, profile)) {
          rules.push({ ...r, coarse: r.coarse || isCoarse });
        }
      }
      i = j;
      continue;
    }
    const brace = text.indexOf("{", i);
    if (brace === -1) break;
    const selText = text.slice(i, brace).trim();
    const close = text.indexOf("}", brace + 1);
    if (close === -1) break;
    const decls = parseDeclarations(text.slice(brace + 1, close));
    for (const rawSel of selText.split(",")) {
      const sel = rawSel.trim();
      if (sel) rules.push({ sel, decls, coarse: false });
    }
    i = close + 1;
  }
  return rules;
}

function parsePx(val, vars = {}) {
  if (!val) return null;
  let s = String(val).trim();
  const varMatch = s.match(/^var\(\s*(--[a-zA-Z0-9_-]+)\s*(?:,\s*([^)]+))?\)$/);
  if (varMatch) {
    const hasVar = vars && typeof vars === "object" && varMatch[1] in vars;
    s = (hasVar ? vars[varMatch[1]] : varMatch[2] || "").trim();
  }
  const m = s.match(/^(-?\d+(?:\.\d+)?)px$/i);
  return m ? Number(m[1]) : null;
}

function parseVh(val, viewportHeight = 844) {
  if (!val) return null;
  const m = String(val).trim().match(/^(-?\d+(?:\.\d+)?)vh$/i);
  return m ? (Number(m[1]) * viewportHeight) / 100 : null;
}

function collectRootVars(rules) {
  const vars = {};
  for (const r of rules) {
    if (r.sel.trim() === ":root") {
      for (const [k, v] of Object.entries(r.decls)) {
        if (k.startsWith("--")) vars[k] = v;
      }
    }
  }
  return vars;
}

function horizontalPaddingPx(decls, vars = {}) {
  let left = 0;
  let right = 0;
  if (decls.padding) {
    const parts = decls.padding.trim().split(/\s+/).map((p) => parsePx(p, vars));
    if (parts.length === 1 && parts[0] !== null) {
      left = right = parts[0];
    } else if (parts.length === 2 || parts.length === 3) {
      if (parts[1] !== null) left = right = parts[1];
    } else if (parts.length === 4) {
      if (parts[1] !== null) right = parts[1];
      if (parts[3] !== null) left = parts[3];
    }
  }
  if (decls["padding-inline"]) {
    const parts = decls["padding-inline"].trim().split(/\s+/).map((p) => parsePx(p, vars));
    if (parts.length === 1 && parts[0] !== null) {
      left = right = parts[0];
    } else if (parts.length >= 2) {
      if (parts[0] !== null) left = parts[0];
      if (parts[1] !== null) right = parts[1];
    }
  }
  const pl = parsePx(decls["padding-left"], vars);
  const pr = parsePx(decls["padding-right"], vars);
  if (pl !== null) left = pl;
  if (pr !== null) right = pr;
  return left + right;
}

function parseAttrs(attrStr) {
  const attrs = {};
  const re = /([a-zA-Z_:][\w:.-]*)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+)))?/g;
  let m;
  while ((m = re.exec(attrStr)) !== null) {
    attrs[m[1].toLowerCase()] = m[2] ?? m[3] ?? m[4] ?? "";
  }
  return attrs;
}

const INACTIVE_PSEUDO_RE = /:(hover|active|focus|focus-visible|focus-within|disabled|empty|checked)\b/i;

function compileCompound(compound) {
  let s = compound.trim();
  if (!s || INACTIVE_PSEUDO_RE.test(s)) return null;

  const notAttrs = [];
  s = s.replace(/:not\(\[([a-zA-Z0-9_-]+)(?:="([^"]*)")?\]\)/g, (_, k, v) => {
    notAttrs.push([k.toLowerCase(), v]);
    return "";
  });
  if (/:not\(|:has\(/.test(s)) return null;

  const attrs = [];
  s = s.replace(/\[([a-zA-Z0-9_-]+)(?:="([^"]*)")?\]/g, (_, k, v) => {
    attrs.push([k.toLowerCase(), v]);
    return "";
  });

  const classes = [];
  s = s.replace(/\.([a-zA-Z0-9_-]+)/g, (_, c) => {
    classes.push(c);
    return "";
  });

  const ids = [];
  s = s.replace(/#([a-zA-Z0-9_-]+)/g, (_, id) => {
    ids.push(id);
    return "";
  });

  const tag = s.replace(/:[a-zA-Z0-9_-]+(\([^)]*\))?/g, "").trim().toLowerCase();
  return { tag: tag === "*" ? "" : tag, classes, ids, attrs, notAttrs };
}

function matchCompiledCompound(el, c) {
  if (c.tag && c.tag !== el.tag) return false;
  for (let i = 0; i < c.classes.length; i++) {
    if (!el.classes.includes(c.classes[i])) return false;
  }
  for (let i = 0; i < c.ids.length; i++) {
    if (el.attrs.id !== c.ids[i]) return false;
  }
  for (let i = 0; i < c.attrs.length; i++) {
    const [k, v] = c.attrs[i];
    if (!(k in el.attrs)) return false;
    if (v !== undefined && el.attrs[k] !== v) return false;
  }
  for (let i = 0; i < c.notAttrs.length; i++) {
    const [k, v] = c.notAttrs[i];
    if (k === "class" && v === undefined) {
      if (el.classes.length > 0) return false;
    } else if (v === undefined) {
      if (k in el.attrs) return false;
    } else if (el.attrs[k] === v) {
      return false;
    }
  }
  return true;
}

function compileRule(r) {
  const trimmed = r.sel.trim();
  if (/::(?!before$|after$)[a-zA-Z0-9_-]+$/i.test(trimmed)) return null;
  const isPseudo = /::(before|after)$/i.test(trimmed);
  const clean = trimmed.replace(/::(before|after)$/i, "").trim();
  if (!clean || /[+~]/.test(clean)) return null;

  const rawTokens = [];
  let buf = "";
  let inBracket = 0;
  let inParen = 0;
  for (const ch of clean) {
    if (ch === "[") inBracket++;
    else if (ch === "]") inBracket = Math.max(0, inBracket - 1);
    else if (ch === "(") inParen++;
    else if (ch === ")") inParen = Math.max(0, inParen - 1);

    if (!inBracket && !inParen && ch === ">") {
      if (buf.trim()) rawTokens.push(buf.trim());
      rawTokens.push(">");
      buf = "";
    } else if (!inBracket && !inParen && /\s/.test(ch)) {
      if (buf.trim()) {
        rawTokens.push(buf.trim());
        buf = "";
      }
    } else {
      buf += ch;
    }
  }
  if (buf.trim()) rawTokens.push(buf.trim());
  if (!rawTokens.length) return null;

  const tokens = [];
  for (const tok of rawTokens) {
    if (tok === ">") {
      tokens.push(">");
    } else {
      const comp = compileCompound(tok);
      if (!comp) return null;
      tokens.push(comp);
    }
  }
  const last = tokens[tokens.length - 1];
  if (last === ">") return null;
  return { sel: r.sel, decls: r.decls, isPseudo, tokens, last };
}

function matchCompiledRule(el, ancestors, cr) {
  if (!matchCompiledCompound(el, cr.last)) return false;
  const tokens = cr.tokens;
  let ti = tokens.length - 2;
  let ai = ancestors.length - 1;
  while (ti >= 0) {
    if (tokens[ti] === ">") {
      ti--;
      if (ai < 0 || !matchCompiledCompound(ancestors[ai], tokens[ti])) return false;
      ai--;
      ti--;
    } else {
      while (ai >= 0 && !matchCompiledCompound(ancestors[ai], tokens[ti])) ai--;
      if (ai < 0) return false;
      ai--;
      ti--;
    }
  }
  return true;
}

const VOID_TAGS = new Set([
  "area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
  "param", "source", "track", "wbr", "circle", "path", "rect", "line", "polyline",
]);

const INTERACTIVE_TAGS = new Set(["a", "button", "summary", "input", "select"]);

function computeElementStyles(el, ancestors, compiledRules) {
  const base = {};
  const pseudo = {};
  for (let i = 0; i < compiledRules.length; i++) {
    const cr = compiledRules[i];
    if (matchCompiledRule(el, ancestors, cr)) {
      Object.assign(cr.isPseudo ? pseudo : base, cr.decls);
    }
  }
  return { base, pseudo };
}

const COMPILED_CACHE = new WeakMap();

function getCompiledRules(rules) {
  let cached = COMPILED_CACHE.get(rules);
  if (cached) return cached;
  const compiled = [];
  for (const r of rules) {
    const cr = compileRule(r);
    if (cr) compiled.push(cr);
  }
  cached = {
    compiled,
    vars: collectRootVars(rules),
    displayRules: compiled.filter((cr) => !cr.isPseudo && "display" in cr.decls),
    heightRules: compiled.filter((cr) => !cr.isPseudo && ("height" in cr.decls || "min-height" in cr.decls)),
  };
  COMPILED_CACHE.set(rules, cached);
  return cached;
}

export function auditHtml(htmlText, rules, route = "unknown") {
  const stack = [];
  const targets = [];
  const { compiled, vars, displayRules, heightRules } = getCompiledRules(rules);
  const tagRe = /<!--[\s\S]*?-->|<\/?([a-zA-Z][a-zA-Z0-9-]*)([^>]*?)(\/?)>/g;
  let lastIndex = 0;
  let m;

  while ((m = tagRe.exec(htmlText)) !== null) {
    // Accumulate text between tags into any open interactive target on the stack.
    if (m.index > lastIndex && stack.length) {
      const chunk = htmlText.slice(lastIndex, m.index);
      for (let k = stack.length - 1; k >= 0; k--) {
        if (stack[k]._target) {
          stack[k]._target.inner += chunk;
          break;
        }
      }
    }
    lastIndex = tagRe.lastIndex;

    const raw = m[0];
    if (raw.startsWith("<!--")) continue;

    const tag = m[1].toLowerCase();
    const isClose = raw.startsWith("</");
    if (isClose) {
      for (let k = stack.length - 1; k >= 0; k--) {
        if (stack[k].tag === tag) {
          stack.splice(k);
          break;
        }
      }
      continue;
    }

    const attrs = parseAttrs(m[2]);
    const classes = (attrs.class || "").split(/\s+/).filter(Boolean);
    const parentHidden = stack.some((s) => s.hidden);
    const el = { tag, attrs, classes, hidden: parentHidden || "hidden" in attrs };

    const ancestors = stack.slice();
    if (!el.hidden) {
      let disp = "";
      for (let i = 0; i < displayRules.length; i++) {
        const cr = displayRules[i];
        if (matchCompiledRule(el, ancestors, cr)) {
          disp = cr.decls.display;
        }
      }
      if (disp === "none") el.hidden = true;
    }

    if (tag === "circle" && stack.length) {
      const parentAnchor = [...stack].reverse().find((s) => s.tag === "a" && s._target);
      if (parentAnchor && attrs.r) {
        const r = Number(attrs.r);
        if (Number.isFinite(r)) {
          parentAnchor._target.circleDiameters.push(r * 2);
        }
      }
    }

    // Propagate explicit child heights (e.g. .wm-compact inside a.minimap) to enclosing targets.
    if (!el.hidden && stack.length) {
      const parentTarget = [...stack].reverse().find((s) => s._target);
      if (parentTarget) {
        let childH = 0;
        for (let i = 0; i < heightRules.length; i++) {
          const cr = heightRules[i];
          if (matchCompiledRule(el, ancestors, cr)) {
            const h = parsePx(cr.decls["min-height"], vars) ?? parsePx(cr.decls.height, vars) ?? parseVh(cr.decls.height) ?? 0;
            if (h > childH) childH = h;
          }
        }
        if (childH > parentTarget._target.childMinH) {
          parentTarget._target.childMinH = childH;
        }
      }
    }

    const isHiddenInput = tag === "input" && (attrs.type || "").toLowerCase() === "hidden";
    const isInteractive = INTERACTIVE_TAGS.has(tag) && !isHiddenInput;
    if (isInteractive && !el.hidden) {
      const { base, pseudo } = computeElementStyles(el, ancestors, compiled);
      if ((base.display || "").toLowerCase() !== "none") {
        const target = {
          route,
          tag,
          classes,
          href: attrs.href || "",
          ariaLabel: attrs["aria-label"] || "",
          base,
          pseudo,
          inner: "",
          circleDiameters: [],
          childMinH: 0,
        };
        el._target = target;
        targets.push(target);
      }
    }

    const selfClose = m[3] === "/" || VOID_TAGS.has(tag);
    if (!selfClose) stack.push(el);
  }

  const offenders = [];
  const chartStrips = [];
  for (const t of targets) {
    // SVG map pin hit circle: diameter in viewBox units, scaled by caller if needed.
    if (t.classes.includes("wm-dot")) {
      const maxD = t.circleDiameters.length ? Math.max(...t.circleDiameters) : 0;
      if (maxD < MIN_TOUCH_PX) {
        offenders.push({ route, tag: t.tag, class: t.classes.join(" "), width: maxD, height: maxD, reason: "svg hit circle < 44" });
      }
      continue;
    }
    // Documented narrow chart strip (.histo a.hit): stays as-is to avoid neighbor overlap.
    if (t.classes.includes("hit")) {
      chartStrips.push({ route, tag: t.tag, class: t.classes.join(" "), documented: true, width: 12, height: 96 });
      continue;
    }

    // Stretched overlay pseudo-element (e.g. .stretch-link::after { position: absolute; inset: 0; })
    // expands the hit box to the entire enclosing card.
    const isStretchOverlay =
      (t.pseudo.position || "").toLowerCase() === "absolute" &&
      String(t.pseudo.inset || "").trim() === "0";

    const minH = parsePx(t.base["min-height"], vars) ?? parsePx(t.base["height"], vars) ?? 0;
    const minW = parsePx(t.base["min-width"], vars) ?? parsePx(t.base["width"], vars) ?? 0;
    const pMinH = parsePx(t.pseudo["min-height"], vars) ?? parsePx(t.pseudo["height"], vars) ?? 0;
    const pMinW = parsePx(t.pseudo["min-width"], vars) ?? parsePx(t.pseudo["width"], vars) ?? 0;

    // Cards/rows/full-width links span container width (~358px at 390px viewport).
    const isBlockFull = t.classes.some((c) =>
      ["card", "qs-cover-name", "qs-zone-name", "qs-qcard", "eco-rich", "eco-group-link", "eco-shut", "eco-btab", "g-row", "g-seat-row"].includes(c)
    );
    const disp = (t.base.display || "").toLowerCase();
    const isSummaryBlock = t.tag === "summary" && !disp.startsWith("inline");
    const isFullWidth =
      isStretchOverlay ||
      isBlockFull ||
      isSummaryBlock ||
      disp === "flex" ||
      disp === "block" ||
      disp === "grid" ||
      disp === "-webkit-box" ||
      t.base.width === "100%";
    const text = t.inner.replace(/\s+/g, " ").trim();
    const padX = horizontalPaddingPx(t.base, vars);
    const labelLen = Math.max(text.length, t.ariaLabel.length);
    const textEstW = Math.max(19, labelLen * 7 + padX);
    const isCardLink = t.classes.includes("card");
    const effW = Math.max(minW, pMinW, isFullWidth ? 320 : textEstW);
    const effH = Math.max(minH, pMinH, t.childMinH, isStretchOverlay || isCardLink ? MIN_TOUCH_PX : 0);

    if (effH < MIN_TOUCH_PX || effW < MIN_TOUCH_PX) {
      offenders.push({
        route,
        tag: t.tag,
        class: t.classes.join(" "),
        href: t.href,
        width: effW,
        height: effH,
      });
    }
  }
  return { route, total: targets.length, offenders, chartStrips };
}

export function loadAppRules(appDir, profile = DEFAULT_PROFILE) {
  const files = [];
  const appCss = path.join(appDir, "app.css");
  if (fs.existsSync(appCss)) files.push(appCss);

  const viewsDir = path.join(appDir, "views");
  if (fs.existsSync(viewsDir) && fs.statSync(viewsDir).isDirectory()) {
    const viewCss = fs.readdirSync(viewsDir)
      .filter((name) => name.endsWith(".css"))
      .sort()
      .map((name) => path.join(viewsDir, name));
    files.push(...viewCss);
  }

  const css = files.map((f) => fs.readFileSync(f, "utf8")).join("\n");
  return parseCssRules(css, profile);
}
