/*
 * docsmith demo - browser approximation of the Python rules.
 *
 * IMPORTANT: this file is NOT docsmith. It is a JavaScript re-implementation of
 * the subset of rules in docsmith/invoice.py and docsmith/tables.py, used only
 * so that this static page can show what the library does without a server.
 * The Python library is authoritative. The three bundled sample outputs were
 * produced by running the real Python library (see site/tools/generate_demo_data.py)
 * and are shown as-is.
 *
 * No frameworks, no build step, no network calls.
 */
(function (global) {
  'use strict';

  var REVIEW_THRESHOLD = 0.6;
  var CONFIDENCE_NOTE =
    'confidence is a rule-strength score in [0, 1], not a calibrated probability';

  /* ------------------------------------------------------------------ */
  /* Shared helpers - ports of docsmith/tables.py::parse_number and the  */
  /* amount/date helpers in docsmith/invoice.py.                        */
  /* ------------------------------------------------------------------ */

  var CURRENCY_SYMBOLS = '$€£₩¥';
  var DATE_LIKE_SOURCE = '\\d{4}[-/.]\\d{1,2}[-/.]\\d{1,2}|\\d{1,2}[-/.]\\d{1,2}[-/.]\\d{2,4}';
  var AMOUNT_TOKEN_SOURCE =
    '(?:[$€£₹¥]\\s*)?\\(?-?(?:\\d[\\d, ]*(?:\\.\\d+)?|\\.\\d+)\\)?';

  function parseNumber(raw) {
    var text = String(raw == null ? '' : raw).trim();
    if (!text) return null;
    var negative = false;
    if (text.charAt(0) === '(' && text.charAt(text.length - 1) === ')') {
      negative = true;
      text = text.slice(1, -1).trim();
    }
    if (text.slice(-1) === '%') text = text.slice(0, -1).trim();
    if (text && CURRENCY_SYMBOLS.indexOf(text.charAt(0)) >= 0) text = text.slice(1).trim();
    if (text && CURRENCY_SYMBOLS.indexOf(text.charAt(text.length - 1)) >= 0) {
      text = text.slice(0, -1).trim();
    }
    text = text.replace(/ /g, ' ').replace(/ /g, '');
    if (!text) return null;

    var hasComma = text.indexOf(',') >= 0;
    var hasDot = text.indexOf('.') >= 0;
    if (hasComma && hasDot && text.lastIndexOf(',') > text.lastIndexOf('.')) {
      return null; /* ambiguous, e.g. 1.234,56 - kept as text on purpose */
    }
    if (hasDot && (text.match(/\./g) || []).length > 1) return null;
    if (hasComma) text = text.split(',').join('');
    if (text.slice(-1) === '-') {
      negative = true;
      text = text.slice(0, -1);
    }
    if (!/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$/.test(text)) return null;
    var value = parseFloat(text);
    if (!isFinite(value)) return null;
    return negative ? -value : value;
  }

  function amountMatches(line) {
    var cleaned = line.replace(new RegExp(DATE_LIKE_SOURCE, 'g'), function (m) {
      return new Array(m.length + 1).join(' ');
    });
    var re = new RegExp(AMOUNT_TOKEN_SOURCE, 'g');
    var out = [];
    var m;
    while ((m = re.exec(cleaned)) !== null) {
      if (cleaned.substr(m.index + m[0].length, 1) === '%') continue; /* a rate */
      var value = parseNumber(m[0]);
      if (value !== null) out.push({ value: value, start: m.index });
    }
    return out;
  }

  function firstNumberAfter(line, position) {
    var matches = amountMatches(line);
    for (var i = 0; i < matches.length; i++) {
      if (matches[i].start >= position) return matches[i].value;
    }
    return null;
  }

  function clean(value) {
    return String(value)
      .replace(/\s+/g, ' ')
      .replace(/^[ \t:;,\-#]+/, '')
      .replace(/[ \t:;,\-#]+$/, '');
  }

  function round2(value) {
    return Math.round(value * 100) / 100;
  }

  /*
   * CPython's builtin sum() uses Neumaier compensated summation for floats
   * (since 3.12). This reproduces it so the column stats match Python
   * exactly instead of drifting on the last decimal digit.
   */
  function compensatedSum(values) {
    var sum = 0;
    var compensation = 0;
    for (var i = 0; i < values.length; i++) {
      var value = values[i];
      var next = sum + value;
      if (Math.abs(sum) >= Math.abs(value)) {
        compensation += (sum - next) + value;
      } else {
        compensation += (value - next) + sum;
      }
      sum = next;
    }
    return sum + compensation;
  }

  function missingField(name, note) {
    return { value: null, confidence: 0.0, evidence: '', note: note || '' };
  }

  /* ------------------------------------------------------------------ */
  /* Invoice rules - port of docsmith/invoice.py                          */
  /* ------------------------------------------------------------------ */

  var VENDOR_LABEL =
    /^(?:bill(?:ed)?\s*from|invoiced?\s*by|issued\s*by|from|supplier|vendor|seller|company)\s*[:\-]\s*(.*)$/i;
  var NOT_VENDOR_LINE =
    /invoice|inv[ -]?no|date|total|amount|tax|vat|gst|subtotal|due|bill\s*to|ship\s*to|customer|client|phone|fax|email|www\.|https?:|@/i;

  function vendorField(lines) {
    var nonEmpty = [];
    for (var i = 0; i < lines.length; i++) {
      if (lines[i].trim()) nonEmpty.push({ index: i, line: lines[i].trim() });
    }
    var limit = Math.min(nonEmpty.length, 40);
    for (var position = 0; position < limit; position++) {
      var line = nonEmpty[position].line;
      var match = VENDOR_LABEL.exec(line);
      if (!match) continue;
      var rest = clean(match[1]);
      if (rest) {
        return {
          value: rest,
          confidence: 0.9,
          evidence: line,
          note: 'matched an explicit vendor/supplier label'
        };
      }
      if (position + 1 < nonEmpty.length) {
        var following = clean(nonEmpty[position + 1].line);
        if (following && !NOT_VENDOR_LINE.test(following)) {
          return {
            value: following,
            confidence: 0.8,
            evidence: line + ' / ' + following,
            note: 'label was on its own line; used the next line'
          };
        }
      }
    }
    var head = Math.min(nonEmpty.length, 5);
    for (var j = 0; j < head; j++) {
      var candidate = clean(nonEmpty[j].line);
      if (!candidate || NOT_VENDOR_LINE.test(candidate)) continue;
      if (candidate.length < 2 || candidate.length > 80) continue;
      var digits = (candidate.match(/[0-9]/g) || []).length;
      var confidence = 0.5;
      var note = 'no vendor label found; used the first non-label line';
      if (digits > candidate.length / 3) {
        confidence = 0.35;
        note = 'no vendor label found and the first line looks like an address or ID';
      }
      return { value: candidate, confidence: confidence, evidence: nonEmpty[j].line, note: note };
    }
    return missingField('vendor', 'no vendor-like line found in the first lines');
  }

  var INVOICE_LABELLED =
    /\b(?:invoice|inv)\s*(?:no\.?|number|num|nr\.?|#|id)?\s*[:#\-]?\s*([A-Za-z0-9][A-Za-z0-9._/\-]{1,29})/i;
  var INVOICE_PREFIXED = /\b(?:inv|invoice)[-_. ]?[A-Z0-9][A-Z0-9._/\-]{2,29}\b/gi;
  var INVOICE_LOOSE =
    /\binvoice\b\s*[:#\-]?\s*([A-Za-z0-9][A-Za-z0-9._/\-]{2,29})/i;
  var REJECTED_NUMBERS = {
    date: 1, no: 1, number: 1, num: 1, nr: 1, id: 1, total: 1,
    amount: 1, due: 1, to: 1, from: 1, for: 1, ref: 1, page: 1, status: 1
  };

  function looksLikeInvoiceNumber(value) {
    var text = String(value).replace(/^[ .,:;#\-]+/, '').replace(/[ .,:;#\-]+$/, '');
    if (!text || text.length > 30) return false;
    if (!/[0-9]/.test(text)) return false;
    var key = text.toLowerCase().replace(/^\.+/, '').replace(/\.+$/, '');
    if (REJECTED_NUMBERS[key]) return false;
    if (new RegExp('^(?:' + DATE_LIKE_SOURCE + ')$').test(text)) return false;
    return true;
  }

  function invoiceNumberField(lines) {
    var i, match;
    for (i = 0; i < lines.length; i++) {
      var line = lines[i];
      INVOICE_LABELLED.lastIndex = 0;
      match = INVOICE_LABELLED.exec(line);
      if (!match) continue;
      var value = match[1];
      var start = match.index + match[0].length - value.length;
      if (start > 0 && '-_/.'.indexOf(line.charAt(start - 1)) >= 0) {
        var tokenStart = start;
        while (tokenStart > 0 && !/\s/.test(line.charAt(tokenStart - 1))) tokenStart--;
        value = line.slice(tokenStart, start) + value;
      }
      if (looksLikeInvoiceNumber(value)) {
        return {
          value: value.replace(/^[ .,:;#\-]+/, '').replace(/[ .,:;#\-]+$/, ''),
          confidence: 0.9,
          evidence: line.trim(),
          note: 'matched an explicit invoice number label'
        };
      }
    }
    for (i = 0; i < lines.length; i++) {
      INVOICE_PREFIXED.lastIndex = 0;
      match = INVOICE_PREFIXED.exec(lines[i]);
      if (match && looksLikeInvoiceNumber(match[0])) {
        return {
          value: match[0].replace(/^[ .,:;#\-]+/, '').replace(/[ .,:;#\-]+$/, ''),
          confidence: 0.8,
          evidence: lines[i].trim(),
          note: 'found an INV-... style identifier'
        };
      }
    }
    for (i = 0; i < lines.length; i++) {
      INVOICE_LOOSE.lastIndex = 0;
      match = INVOICE_LOOSE.exec(lines[i]);
      if (match && looksLikeInvoiceNumber(match[1])) {
        return {
          value: match[1].replace(/^[ .,:;#\-]+/, '').replace(/[ .,:;#\-]+$/, ''),
          confidence: 0.55,
          evidence: lines[i].trim(),
          note: "only a loose 'invoice ...' match; verify this value"
        };
      }
    }
    return missingField('invoice_no', 'no invoice number with a digit was found');
  }

  var MONTHS = {
    jan: 1, feb: 2, mar: 3, apr: 4, may: 5, jun: 6,
    jul: 7, aug: 8, sep: 9, oct: 10, nov: 11, dec: 12
  };
  var MONTH_PATTERN = '(jan|feb|mar|apr|may|jun|jul|aug|sept|sep|oct|nov|dec)[a-z]*\\.?,?';

  function makeDate(year, month, day) {
    if (year < 100) year += 2000;
    if (month < 1 || month > 12 || day < 1 || day > 31) return null;
    var probe = new Date(Date.UTC(year, month - 1, day));
    if (probe.getUTCFullYear() !== year || probe.getUTCMonth() !== month - 1 || probe.getUTCDate() !== day) {
      return null;
    }
    var mm = month < 10 ? '0' + month : String(month);
    var dd = day < 10 ? '0' + day : String(day);
    return year + '-' + mm + '-' + dd;
  }

  function dateScore(confidence, isDateLine, dueOnly) {
    var score = confidence;
    if (isDateLine) score = Math.min(0.97, score + 0.05);
    if (dueOnly) score -= 0.15;
    return score;
  }

  function dateCandidates(lines) {
    var candidates = [];
    var reIso = /\b(20\d{2})[-/.](\d{1,2})[-/.](\d{1,2})\b/g;
    var reDayMonth = new RegExp('\\b(\\d{1,2})[ \\t]+' + MONTH_PATTERN + '[ \\t]+(\\d{4})\\b', 'gi');
    var reMonthDay = new RegExp('\\b' + MONTH_PATTERN + '[ \\t]+(\\d{1,2}),?[ \\t]+(\\d{4})\\b', 'gi');
    var reNumeric = /\b(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2,4})\b/g;

    for (var i = 0; i < lines.length; i++) {
      var stripped = lines[i].trim();
      if (!stripped) continue;
      var low = stripped.toLowerCase();
      var isDateLine = low.indexOf('date') >= 0;
      var dueOnly = low.indexOf('due date') >= 0 && low.indexOf('invoice date') < 0;
      var m;

      reIso.lastIndex = 0;
      while ((m = reIso.exec(stripped)) !== null) {
        var iso = makeDate(parseInt(m[1], 10), parseInt(m[2], 10), parseInt(m[3], 10));
        if (iso) candidates.push([dateScore(0.9, isDateLine, dueOnly), iso, stripped, '']);
      }

      reDayMonth.lastIndex = 0;
      while ((m = reDayMonth.exec(stripped)) !== null) {
        var iso2 = makeDate(parseInt(m[3], 10), MONTHS[m[2].toLowerCase().slice(0, 3)], parseInt(m[1], 10));
        if (iso2) candidates.push([dateScore(0.9, isDateLine, dueOnly), iso2, stripped, '']);
      }

      reMonthDay.lastIndex = 0;
      while ((m = reMonthDay.exec(stripped)) !== null) {
        var iso3 = makeDate(parseInt(m[3], 10), MONTHS[m[1].toLowerCase().slice(0, 3)], parseInt(m[2], 10));
        if (iso3) candidates.push([dateScore(0.9, isDateLine, dueOnly), iso3, stripped, '']);
      }

      reNumeric.lastIndex = 0;
      while ((m = reNumeric.exec(stripped)) !== null) {
        var first = parseInt(m[1], 10);
        var second = parseInt(m[2], 10);
        var yearRaw = parseInt(m[3], 10);
        var year = yearRaw < 100 ? yearRaw + 2000 : yearRaw;
        var iso4 = null;
        var note = '';
        var confidence;
        if (first > 12 && second <= 12) {
          iso4 = makeDate(year, second, first);
          confidence = 0.85;
        } else if (second > 12 && first <= 12) {
          iso4 = makeDate(year, first, second);
          confidence = 0.85;
        } else if (first <= 12 && second <= 12) {
          iso4 = makeDate(year, second, first);
          note = 'day/month order is ambiguous; assumed DD/MM/YYYY';
          confidence = 0.4;
        } else {
          continue;
        }
        if (iso4) candidates.push([dateScore(confidence, isDateLine, dueOnly), iso4, stripped, note]);
      }
    }
    return candidates;
  }

  function dateField(lines) {
    var candidates = dateCandidates(lines);
    if (!candidates.length) return missingField('date', 'no recognisable date found');
    var best = candidates[0];
    for (var i = 1; i < candidates.length; i++) {
      if (candidates[i][0] > best[0]) best = candidates[i];
    }
    var note = best[3];
    if (note) note += '; verify against the source';
    return {
      value: best[1],
      confidence: Math.min(0.95, best[0]),
      evidence: best[2],
      note: note
    };
  }

  var CURRENCY_CODES = [
    'USDC', 'USDT', 'USD', 'EUR', 'GBP', 'INR', 'JPY', 'CAD', 'AUD', 'CNY',
    'RMB', 'SGD', 'CHF', 'HKD', 'NZD', 'ZAR', 'BRL', 'MXN', 'AED'
  ];
  var CURRENCY_CODE_RE = new RegExp('\\b(' + CURRENCY_CODES.join('|') + ')\\b', 'g');
  var SYMBOL_CURRENCY = {
    '$': ['USD', 0.55, 'the $ symbol is used by USD, CAD and AUD'],
    '€': ['EUR', 0.85, ''],
    '£': ['GBP', 0.85, ''],
    '₹': ['INR', 0.85, ''],
    '¥': ['JPY', 0.5, 'the ¥ symbol is used by JPY and CNY']
  };

  function currencyField(lines, warnings) {
    var counts = {};
    var symbolCounts = {};
    var i, symbol;
    for (i = 0; i < lines.length; i++) {
      var upper = lines[i].toUpperCase();
      CURRENCY_CODE_RE.lastIndex = 0;
      var m;
      while ((m = CURRENCY_CODE_RE.exec(upper)) !== null) {
        var code = m[1] === 'RMB' ? 'CNY' : m[1];
        counts[code] = (counts[code] || 0) + 1;
      }
      for (symbol in SYMBOL_CURRENCY) {
        if (!Object.prototype.hasOwnProperty.call(SYMBOL_CURRENCY, symbol)) continue;
        if (lines[i].indexOf(symbol) >= 0) {
          symbolCounts[symbol] = (symbolCounts[symbol] || 0) + 1;
        }
      }
    }
    var codeKeys = Object.keys(counts);
    if (codeKeys.length) {
      var bestCode = codeKeys[0];
      for (i = 1; i < codeKeys.length; i++) {
        if (counts[codeKeys[i]] > counts[bestCode]) bestCode = codeKeys[i];
      }
      var conflict = null;
      for (symbol in symbolCounts) {
        if (!Object.prototype.hasOwnProperty.call(symbolCounts, symbol)) continue;
        if (SYMBOL_CURRENCY[symbol][0] !== bestCode) conflict = symbol;
      }
      if (conflict) {
        warnings.push(
          'Currency conflict: the code ' + bestCode + ' appears, but so does the symbol ' +
          conflict + '; the explicit code was used.'
        );
      }
      return {
        value: bestCode,
        confidence: 0.95,
        evidence: 'explicit code ' + bestCode,
        note: ''
      };
    }
    var symbolKeys = Object.keys(symbolCounts);
    if (symbolKeys.length) {
      var bestSymbol = symbolKeys[0];
      for (i = 1; i < symbolKeys.length; i++) {
        if (symbolCounts[symbolKeys[i]] > symbolCounts[bestSymbol]) bestSymbol = symbolKeys[i];
      }
      var info = SYMBOL_CURRENCY[bestSymbol];
      var note = info[2];
      if (info[1] < REVIEW_THRESHOLD) {
        note = note + '; verify the currency before charging anything';
      }
      return {
        value: info[0],
        confidence: info[1],
        evidence: 'symbol ' + bestSymbol + ' appears ' + symbolCounts[bestSymbol] + ' time(s)',
        note: note
      };
    }
    return missingField('currency', 'no currency code or symbol found');
  }

  var TOTAL_LABELS = [
    ['amount due', 0.95],
    ['total due', 0.95],
    ['balance due', 0.9],
    ['grand total', 0.92],
    ['invoice total', 0.92],
    ['total amount', 0.9],
    ['total', 0.75]
  ];

  function isWord(text, position, length) {
    var beforeOk = position === 0 || !/[0-9A-Za-z]/.test(text.charAt(position - 1));
    var afterOk = position + length >= text.length || !/[0-9A-Za-z]/.test(text.charAt(position + length));
    return beforeOk && afterOk;
  }

  function totalLabelHits(line) {
    var low = line.toLowerCase();
    var hits = [];
    for (var priority = 0; priority < TOTAL_LABELS.length; priority++) {
      var label = TOTAL_LABELS[priority][0];
      var confidence = TOTAL_LABELS[priority][1];
      var start = 0;
      while (true) {
        var position = low.indexOf(label, start);
        if (position === -1) break;
        start = position + 1;
        if (!isWord(low, position, label.length)) continue;
        if (label === 'total') {
          var before = low.slice(0, position).replace(/\s+$/, '');
          var after = low.slice(position + label.length).replace(/^\s+/, '');
          if (before.endsWith('sub') || before.endsWith('sub-')) continue;
          if (/^(tax|vat|gst|discount)/.test(after)) continue;
        }
        hits.push({ priority: priority, confidence: confidence, label: label, position: position });
      }
    }
    return hits;
  }

  function totalField(lines, warnings) {
    var candidates = [];
    for (var i = 0; i < lines.length; i++) {
      var hits = totalLabelHits(lines[i]);
      if (!hits.length) continue;
      hits.sort(function (a, b) { return a.priority - b.priority; });
      var hit = hits[0];
      var value = firstNumberAfter(lines[i], hit.position);
      var note = '';
      if (value === null || value === undefined) {
        var amounts = amountMatches(lines[i]);
        if (!amounts.length) continue;
        value = amounts[amounts.length - 1].value;
        hit.confidence -= 0.2;
        note = 'the amount appears before the label; verify the row layout';
      }
      candidates.push({
        priority: hit.priority,
        confidence: hit.confidence,
        value: value,
        evidence: lines[i].trim(),
        note: note
      });
    }
    if (!candidates.length) {
      return missingField('total', 'no total-like label with an amount was found');
    }
    var bestPriority = candidates[0].priority;
    for (i = 1; i < candidates.length; i++) {
      if (candidates[i].priority < bestPriority) bestPriority = candidates[i].priority;
    }
    var best = candidates.filter(function (c) { return c.priority === bestPriority; });
    var chosen = best[0];
    var distinct = {};
    for (i = 0; i < best.length; i++) distinct[round2(best[i].value)] = 1;
    var distinctCount = Object.keys(distinct).length;
    if (best.length > 1 && distinctCount > 1) {
      var alternatives = best.map(function (c) {
        return c.value.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) +
          ' (' + c.evidence + ')';
      }).join(', ');
      chosen.note = 'conflicting ' + JSON.stringify(TOTAL_LABELS[chosen.priority][0]) +
        ' lines: ' + alternatives + '; used the first one';
      chosen.confidence = 0.45;
      warnings.push('Multiple conflicting totals were found; the total is not safe to auto-post.');
    }
    return {
      value: round2(chosen.value),
      confidence: chosen.confidence,
      evidence: chosen.evidence,
      note: chosen.note
    };
  }

  var TAX_LABELS = [
    ['sales tax', 0.9],
    ['tax amount', 0.9],
    ['vat', 0.85],
    ['gst', 0.85],
    ['tax', 0.7]
  ];

  function taxFields(lines) {
    var amountField = null;
    var rateField = null;
    for (var i = 0; i < lines.length; i++) {
      var low = lines[i].toLowerCase();
      var position = -1;
      var labelConfidence = 0.0;
      for (var j = 0; j < TAX_LABELS.length; j++) {
        var label = TAX_LABELS[j][0];
        var found = low.indexOf(label);
        if (found !== -1 && isWord(low, found, label.length)) {
          position = found;
          labelConfidence = TAX_LABELS[j][1];
          break;
        }
      }
      if (position === -1) continue;
      var amount = firstNumberAfter(lines[i], position);
      if (amount !== null && amount !== undefined && amountField === null) {
        amountField = {
          value: round2(amount),
          confidence: Math.min(0.9, labelConfidence + 0.05),
          evidence: lines[i].trim(),
          note: ''
        };
      }
      var rateRe = /(\d{1,2}(?:\.\d+)?)\s*%/g;
      var m;
      rateRe.lastIndex = 0;
      while ((m = rateRe.exec(lines[i])) !== null) {
        if (m.index < position) continue;
        var rate = parseNumber(m[1]);
        if (rate !== null && rateField === null) {
          rateField = {
            value: rate,
            confidence: 0.85,
            evidence: lines[i].trim(),
            note: 'percentage shown on the document'
          };
        }
        break;
      }
      if (amountField !== null && rateField !== null) break;
    }
    if (amountField === null) {
      amountField = missingField('tax', 'no tax amount found; it was not derived from the total or a rate');
    }
    if (rateField === null) rateField = missingField('tax_rate', 'no percentage rate found');
    return [amountField, rateField];
  }

  var ITEM_HEADER_HINTS = [
    'description', 'item', 'product', 'service', 'qty', 'quantity',
    'unit price', 'unit cost', 'price', 'amount', 'hours'
  ];
  var STOP_HINTS = [
    'subtotal', 'sub-total', 'sub total', 'total', 'tax', 'vat', 'gst',
    'amount due', 'balance due', 'discount'
  ];
  var SKIP_ROW_HINTS = STOP_HINTS.concat(['invoice', 'date', 'ref', 'number']);

  function lineItemsField(lines) {
    for (var index = 0; index < lines.length; index++) {
      var low = lines[index].toLowerCase();
      var headerHits = 0;
      for (var h = 0; h < ITEM_HEADER_HINTS.length; h++) {
        if (low.indexOf(ITEM_HEADER_HINTS[h]) >= 0) headerHits++;
      }
      if (headerHits < 2) continue;
      var count = 0;
      for (var j = index + 1; j < lines.length; j++) {
        var following = lines[j];
        var followingLow = following.toLowerCase();
        if (!following.trim()) continue;
        var stopped = false;
        for (var s = 0; s < STOP_HINTS.length; s++) {
          if (followingLow.indexOf(STOP_HINTS[s]) >= 0) { stopped = true; break; }
        }
        if (stopped) break;
        if (!/[A-Za-z]/.test(following)) continue;
        if (amountMatches(following).length >= 1) count++;
      }
      return {
        value: count,
        confidence: 0.8,
        evidence: lines[index].trim(),
        note: 'counted non-empty rows after the item header at line ' + (index + 1)
      };
    }
    var fallback = 0;
    for (var k = 0; k < lines.length; k++) {
      var low2 = lines[k].toLowerCase();
      var skip = false;
      for (var t = 0; t < SKIP_ROW_HINTS.length; t++) {
        if (low2.indexOf(SKIP_ROW_HINTS[t]) >= 0) { skip = true; break; }
      }
      if (skip) continue;
      if (!/[A-Za-z]/.test(lines[k])) continue;
      if (amountMatches(lines[k]).length >= 2) fallback++;
    }
    if (fallback) {
      return {
        value: fallback,
        confidence: 0.35,
        evidence: 'counted lines with a label and at least two amounts',
        note: 'no item table header was found; this count is a rough estimate'
      };
    }
    return missingField('line_items', 'no item rows could be counted');
  }

  function extractInvoiceFromText(text) {
    var lines = String(text).split(/\r\n|\r|\n/);
    var warnings = [];

    var fields = {};
    fields.vendor = vendorField(lines);
    fields.invoice_no = invoiceNumberField(lines);
    fields.date = dateField(lines);
    fields.currency = currencyField(lines, warnings);
    fields.total = totalField(lines, warnings);
    var tax = taxFields(lines);
    fields.tax = tax[0];
    fields.tax_rate = tax[1];
    fields.line_items = lineItemsField(lines);

    if (fields.vendor.value !== null && !fields.vendor.note) {
      fields.vendor.note = 'vendor names are heuristic; check the source document';
    }
    if (fields.tax.value === null && fields.tax_rate.value !== null) {
      warnings.push(
        'A tax rate was found but no tax amount; the amount was not calculated ' +
        'because the taxable base is unknown.'
      );
    }
    if (fields.tax.value !== null && fields.total.value !== null && fields.tax.value > fields.total.value) {
      warnings.push('The tax amount is larger than the total; one of them is probably wrong.');
    }

    var required = ['vendor', 'invoice_no', 'date', 'total'];
    var needsReview = false;
    for (var i = 0; i < required.length; i++) {
      var item = fields[required[i]];
      if (!item || item.value === null || item.confidence < REVIEW_THRESHOLD) {
        needsReview = true;
        break;
      }
    }

    var out = {};
    for (var name in fields) {
      if (!Object.prototype.hasOwnProperty.call(fields, name)) continue;
      out[name] = {
        value: fields[name].value,
        confidence: Math.round(fields[name].confidence * 100) / 100,
        evidence: fields[name].evidence,
        note: fields[name].note
      };
    }

    return {
      source: '(pasted text)',
      text_length: String(text).length,
      needs_review: needsReview,
      confidence_note: CONFIDENCE_NOTE,
      fields: out,
      warnings: warnings
    };
  }

  /* ------------------------------------------------------------------ */
  /* Table rules - port of docsmith/tables.py                             */
  /* ------------------------------------------------------------------ */

  var CANDIDATE_DELIMITERS = [',', '\t', ';', '|'];

  function sniffDelimiter(sample) {
    var lines = String(sample).split(/\r\n|\r|\n/).filter(function (line) {
      return line.trim();
    }).slice(0, 30);
    if (!lines.length) return ',';
    var best = ',';
    var bestScore = -1.0;
    for (var c = 0; c < CANDIDATE_DELIMITERS.length; c++) {
      var candidate = CANDIDATE_DELIMITERS[c];
      var counts = lines.map(function (line) {
        return line.split(candidate).length - 1;
      });
      var nonzero = counts.filter(function (n) { return n > 0; });
      if (!nonzero.length) continue;
      var tally = {};
      nonzero.forEach(function (n) { tally[n] = (tally[n] || 0) + 1; });
      var mode = nonzero[0];
      Object.keys(tally).forEach(function (key) {
        if (tally[key] > tally[mode] || (tally[key] === tally[mode] && Number(key) < Number(mode))) {
          mode = Number(key);
        }
      });
      var coverage = nonzero.length / lines.length;
      var consistency = tally[mode] / nonzero.length;
      var score = coverage * consistency + Math.min(mode, 8) * 0.01;
      if (score > bestScore) {
        bestScore = score;
        best = candidate;
      }
    }
    return best;
  }

  function parseCsvRows(text, delimiter) {
    var rows = [];
    var row = [];
    var field = '';
    var inQuotes = false;
    for (var i = 0; i < text.length; i++) {
      var ch = text.charAt(i);
      if (inQuotes) {
        if (ch === '"') {
          if (text.charAt(i + 1) === '"') { field += '"'; i++; continue; }
          inQuotes = false;
          continue;
        }
        field += ch;
        continue;
      }
      if (ch === '"') { inQuotes = true; continue; }
      if (ch === delimiter) { row.push(field); field = ''; continue; }
      if (ch === '\r') continue;
      if (ch === '\n') { row.push(field); rows.push(row); row = []; field = ''; continue; }
      field += ch;
    }
    row.push(field);
    rows.push(row);
    return rows;
  }

  function uniqueHeaders(header) {
    var names = [];
    var seen = {};
    for (var i = 0; i < header.length; i++) {
      var raw = header[i] == null ? '' : String(header[i]);
      var base = raw.replace(/\s+/g, ' ').trim() || 'column_' + (i + 1);
      var key = base.toLowerCase();
      seen[key] = (seen[key] || 0) + 1;
      names.push(seen[key] === 1 ? base : base + '_' + seen[key]);
    }
    return names;
  }

  function normalizeCell(cell) {
    if (cell === null || cell === undefined) return null;
    var text = String(cell).replace(/\s+/g, ' ').trim();
    return text === '' ? null : text;
  }

  function coerceColumn(name, values) {
    var nonEmpty = values.filter(function (v) { return v !== null; });
    var sample = nonEmpty.slice(0, 3).map(String);
    var unique = {};
    nonEmpty.forEach(function (v) { unique[String(v)] = 1; });
    var uniqueCount = Object.keys(unique).length;

    if (!nonEmpty.length) {
      return {
        values: values.slice(),
        stats: {
          name: name, kind: 'empty', non_empty: 0, nulls: values.length,
          unique: 0, min: null, max: null, sum: null, mean: null, unparsed: 0, sample: []
        },
        note: null
      };
    }

    var parsed = nonEmpty.map(function (v) { return { raw: v, num: parseNumber(v) }; });
    var good = parsed.filter(function (p) { return p.num !== null; });
    var ratio = good.length / nonEmpty.length;

    if (ratio < 1.0) {
      var kind = ratio >= 0.5 ? 'mixed' : 'text';
      var note = null;
      if (ratio >= 0.9) {
        note = 'Column ' + JSON.stringify(name) + ' is ' + Math.round(ratio * 100) +
          '% numeric but ' + (nonEmpty.length - good.length) +
          ' value(s) did not parse as numbers, so the column was kept as text.';
      } else if (ratio > 0.0) {
        note = 'Column ' + JSON.stringify(name) + ' is only ' + Math.round(ratio * 100) +
          '% numeric; kept as text.';
      }
      return {
        values: values.slice(),
        stats: {
          name: name, kind: kind, non_empty: nonEmpty.length,
          nulls: values.length - nonEmpty.length, unique: uniqueCount,
          min: null, max: null, sum: null, mean: null,
          unparsed: nonEmpty.length - good.length, sample: sample
        },
        note: note
      };
    }

    var numbers = good.map(function (p) { return p.num; });
    var mapping = {};
    good.forEach(function (p) { mapping[String(p.raw)] = p.num; });
    var coerced = values.map(function (v) {
      if (v === null) return null;
      var num = mapping[String(v)];
      return num % 1 === 0 ? parseInt(num, 10) : num;
    });
    var total = compensatedSum(numbers);
    return {
      values: coerced,
      stats: {
        name: name, kind: 'numeric', non_empty: nonEmpty.length,
        nulls: values.length - nonEmpty.length, unique: uniqueCount,
        min: Math.min.apply(null, numbers), max: Math.max.apply(null, numbers),
        sum: total, mean: total / numbers.length, unparsed: 0, sample: sample
      },
      note: null
    };
  }

  function normalizeTable(text, delimiter) {
    var warnings = [];
    var clean = String(text).replace(/^﻿/, '');
    if (!clean.trim()) throw new Error('The input is empty; nothing to parse.');
    var chosen = delimiter === null || delimiter === undefined ? sniffDelimiter(clean) : delimiter;
    var rawRows = parseCsvRows(clean, chosen).filter(function (row) {
      return row.some(function (cell) { return cell.trim(); });
    });
    if (!rawRows.length) throw new Error('The input has no rows with content.');

    var header = rawRows[0];
    var dataRows = rawRows.slice(1);
    var names = uniqueHeaders(header);
    var width = names.length;

    var cleanedRows = [];
    var ragged = 0;
    dataRows.forEach(function (row) {
      var cells = row.map(normalizeCell);
      if (cells.length < width) { ragged++; cells = cells.concat(new Array(width - cells.length).fill(null)); }
      else if (cells.length > width) { ragged++; cells = cells.slice(0, width); }
      if (cells.some(function (c) { return c !== null; })) cleanedRows.push(cells);
    });
    if (ragged) {
      warnings.push(ragged + ' row(s) did not match the header width; padded or truncated.');
    }

    var keep = [];
    for (var i = 0; i < width; i++) {
      if (cleanedRows.some(function (row) { return row[i] !== null; })) keep.push(i);
    }
    var dropped = width - keep.length;
    if (dropped) warnings.push('Dropped ' + dropped + ' column(s) that were completely empty.');
    names = keep.map(function (i) { return names[i]; });
    cleanedRows = cleanedRows.map(function (row) {
      return keep.map(function (i) { return row[i]; });
    });

    var stats = [];
    var finalRows = cleanedRows.map(function () { return []; });
    for (var c = 0; c < names.length; c++) {
      var columnValues = cleanedRows.map(function (row) { return row[c]; });
      var result = coerceColumn(names[c], columnValues);
      if (result.note) warnings.push(result.note);
      stats.push(result.stats);
      for (var r = 0; r < finalRows.length; r++) finalRows[r].push(result.values[r]);
    }

    return {
      source: '',
      delimiter: chosen,
      row_count: finalRows.length,
      column_count: names.length,
      header: names,
      rows: finalRows,
      stats: stats,
      warnings: warnings
    };
  }

  /* ------------------------------------------------------------------ */
  /* Page wiring                                                          */
  /* ------------------------------------------------------------------ */

  var FIELD_ORDER = ['vendor', 'invoice_no', 'date', 'currency', 'total', 'tax', 'tax_rate', 'line_items'];

  function pretty(value) {
    return JSON.stringify(value, null, 2);
  }

  function escapeHtml(text) {
    return String(text)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function confidenceClass(confidence) {
    if (confidence === null || confidence === undefined) return 'conf-low';
    if (confidence >= 0.9) return 'conf-high';
    if (confidence >= REVIEW_THRESHOLD) return 'conf-mid';
    return 'conf-low';
  }

  function renderInvoiceOutput(container, result) {
    var html = '';
    html += '<div class="review-banner ' + (result.needs_review ? 'review-warn' : 'review-ok') + '">';
    html += result.needs_review
      ? 'needs_review: true &mdash; at least one required field is missing or below the ' + REVIEW_THRESHOLD + ' threshold.'
      : 'needs_review: false &mdash; every required field was found with a confidence of at least ' + REVIEW_THRESHOLD + '.';
    html += '</div>';
    html += '<table class="field-table"><thead><tr><th>field</th><th>value</th><th>conf</th><th>evidence</th></tr></thead><tbody>';
    FIELD_ORDER.forEach(function (name) {
      var field = result.fields[name];
      if (!field) return;
      var value = field.value === null ? '<span class="null">null</span>' : escapeHtml(field.value);
      html += '<tr><th scope="row">' + escapeHtml(name) + '</th>';
      html += '<td>' + value + (field.note ? '<span class="note">' + escapeHtml(field.note) + '</span>' : '') + '</td>';
      html += '<td class="' + confidenceClass(field.confidence) + '">' + field.confidence.toFixed(2) + '</td>';
      html += '<td class="evidence">' + (field.evidence ? escapeHtml(field.evidence) : '&mdash;') + '</td></tr>';
    });
    html += '</tbody></table>';
    if (result.warnings.length) {
      html += '<ul class="warnings">';
      result.warnings.forEach(function (w) { html += '<li>' + escapeHtml(w) + '</li>'; });
      html += '</ul>';
    }
    html += '<p class="note">' + escapeHtml(result.confidence_note) + '.</p>';
    container.innerHTML = html;
    var jsonBox = container.parentNode.querySelector('[data-json]');
    if (jsonBox) jsonBox.textContent = pretty(result);
  }

  function renderTableOutput(container, table) {
    var html = '';
    html += '<p class="meta">delimiter <code>' + escapeHtml(table.delimiter === '\t' ? '\\t' : table.delimiter) +
      '</code> &middot; rows <code>' + table.row_count + '</code> &middot; columns <code>' + table.column_count + '</code></p>';
    html += '<table class="grid"><thead><tr>';
    table.header.forEach(function (name) { html += '<th>' + escapeHtml(name) + '</th>'; });
    html += '</tr></thead><tbody>';
    table.rows.forEach(function (row) {
      html += '<tr>';
      row.forEach(function (cell) {
        html += '<td>' + (cell === null ? '<span class="null">null</span>' : escapeHtml(cell)) + '</td>';
      });
      html += '</tr>';
    });
    html += '</tbody></table>';
    html += '<h4>column stats</h4><table class="grid"><thead><tr><th>column</th><th>kind</th><th>non_empty</th><th>nulls</th><th>unique</th><th>min</th><th>max</th><th>sum</th><th>mean</th></tr></thead><tbody>';
    table.stats.forEach(function (stat) {
      html += '<tr><th scope="row">' + escapeHtml(stat.name) + '</th><td>' + escapeHtml(stat.kind) + '</td>';
      html += '<td>' + stat.non_empty + '</td><td>' + stat.nulls + '</td><td>' + stat.unique + '</td>';
      html += '<td>' + (stat.min === null ? '&mdash;' : stat.min) + '</td>';
      html += '<td>' + (stat.max === null ? '&mdash;' : stat.max) + '</td>';
      html += '<td>' + (stat.sum === null ? '&mdash;' : stat.sum) + '</td>';
      html += '<td>' + (stat.mean === null ? '&mdash;' : stat.mean) + '</td></tr>';
    });
    html += '</tbody></table>';
    if (table.warnings.length) {
      html += '<ul class="warnings">';
      table.warnings.forEach(function (w) { html += '<li>' + escapeHtml(w) + '</li>'; });
      html += '</ul>';
    }
    container.innerHTML = html;
    var jsonBox = container.parentNode.querySelector('[data-json]');
    if (jsonBox) jsonBox.textContent = pretty(table);
  }

  function init() {
    var data = global.DOCSMITH_DEMO;
    if (!data) return;

    var inputBox = document.getElementById('invoice-input');
    var outputBox = document.getElementById('invoice-output');
    var jsonBox = document.getElementById('invoice-json');
    var buttons = Array.prototype.slice.call(document.querySelectorAll('[data-sample]'));

    function runInvoice() {
      var text = inputBox ? inputBox.value : '';
      var result = extractInvoiceFromText(text);
      renderInvoiceOutput(outputBox, result);
      if (jsonBox) jsonBox.textContent = pretty(result);
    }

    buttons.forEach(function (button) {
      button.addEventListener('click', function () {
        var id = button.getAttribute('data-sample');
        for (var i = 0; i < data.samples.length; i++) {
          if (data.samples[i].id === id) {
            inputBox.value = data.samples[i].input;
            break;
          }
        }
        for (var j = 0; j < buttons.length; j++) {
          buttons[j].classList.toggle('is-active', buttons[j] === button);
        }
        runInvoice();
      });
    });

    var parseButton = document.getElementById('invoice-run');
    if (parseButton) parseButton.addEventListener('click', runInvoice);
    if (inputBox) {
      inputBox.addEventListener('input', function () {
        buttons.forEach(function (b) { b.classList.remove('is-active'); });
        runInvoice();
      });
    }

    /* Table demo */
    var tableInput = document.getElementById('table-input');
    var tableOutput = document.getElementById('table-output');
    var tableRun = document.getElementById('table-run');

    function runTable() {
      try {
        var table = normalizeTable(tableInput.value, null);
        renderTableOutput(tableOutput, table);
      } catch (error) {
        tableOutput.innerHTML = '<p class="review-banner review-warn">' + escapeHtml(error.message) + '</p>';
      }
    }
    if (tableRun) tableRun.addEventListener('click', runTable);
    if (tableInput) tableInput.addEventListener('input', runTable);

    if (data.samples.length && inputBox) {
      inputBox.value = data.samples[0].input;
      runInvoice();
    }
    if (data.table && tableInput) {
      tableInput.value = data.table.input;
      runTable();
    }
  }

  var api = {
    extractInvoiceFromText: extractInvoiceFromText,
    normalizeTable: normalizeTable,
    parseNumber: parseNumber,
    sniffDelimiter: sniffDelimiter,
    REVIEW_THRESHOLD: REVIEW_THRESHOLD,
    CONFIDENCE_NOTE: CONFIDENCE_NOTE
  };

  global.DocsmithDemo = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (typeof document !== 'undefined' && document.addEventListener) {
    document.addEventListener('DOMContentLoaded', init);
  }
})(typeof window !== 'undefined' ? window : globalThis);
