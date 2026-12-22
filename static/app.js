/* Апертура — frontend controller (vanilla JS, no build step). */
(() => {
  'use strict';

  const API = '/api/v1';
  const RAW_LIMIT_BYTES = 40 * 1024 * 1024;
  const ALLOWED_TYPES = new Set(['image/jpeg', 'image/png', 'image/webp', 'image/bmp']);
  const MINUS = '\u2212';

  const FALLBACK_DEFAULTS = {
    sphere_d: 0,
    cylinder_d: 0,
    axis_deg: 0,
    viewing_distance_m: null,
    age_years: 30,
    accommodation_amplitude_d: null,
    pupil_mm: 4,
    field_of_view_deg: 45,
    cataract: 0,
    cataract_type: 'nuclear',
    glaucoma: 0,
    amd: 0,
    floaters: 0,
    color_deficiency: 'none',
    color_deficiency_severity: 0.7,
  };
  const FALLBACK_LIMITS = {
    min_dimension: 256,
    max_dimension: 2560,
    default_max_dimension: 2048,
    max_upload_mb: 15,
  };
  const FIELD_RULES = {
    sphere_d: { min: -15, max: 12, step: 0.25 },
    cylinder_d: { min: -6, max: 6, step: 0.25 },
    axis_deg: { min: 0, max: 180, step: 1 },
    age_years: { min: 10, max: 85, step: 1 },
    pupil_mm: { min: 2, max: 8, step: 0.1 },
    field_of_view_deg: { min: 20, max: 100, step: 1 },
    cataract: { min: 0, max: 100, step: 1 },
    glaucoma: { min: 0, max: 100, step: 1 },
    amd: { min: 0, max: 100, step: 1 },
    floaters: { min: 0, max: 100, step: 1 },
    color_deficiency_severity: { min: 0, max: 1, step: 0.05 },
  };
  const BIPOLAR_KEYS = new Set(['sphere_d', 'cylinder_d']);
  const CATARACT_LABELS = { nuclear: 'ядерная', cortical: 'кортикальная', subcapsular: 'субкапсулярная' };
  const CVD_LABELS = { protan: 'протанопия', deutan: 'дейтеранопия', tritan: 'тританопия' };
  const CVD_SHORT = { protan: 'протан', deutan: 'дейтеран', tritan: 'тритан' };

  const PRESET_ICONS = {
    normal: '<svg viewBox="0 0 20 20" width="18" height="18" fill="none"><path d="M2 10s3-4.8 8-4.8S18 10 18 10s-3 4.8-8 4.8S2 10 2 10Z" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"/><circle cx="10" cy="10" r="2.3" fill="currentColor"/></svg>',
    myopia: '<svg viewBox="0 0 20 20" width="18" height="18" fill="none"><circle cx="10" cy="10" r="7.2" stroke="currentColor" stroke-width="1.5"/><path d="M6.5 10h7" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/></svg>',
    hyperopia: '<svg viewBox="0 0 20 20" width="18" height="18" fill="none"><circle cx="10" cy="10" r="7.2" stroke="currentColor" stroke-width="1.5"/><path d="M6.5 10h7M10 6.5v7" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/></svg>',
    astigmatism: '<svg viewBox="0 0 20 20" width="18" height="18" fill="none"><circle cx="10" cy="10" r="7.2" stroke="currentColor" stroke-width="1.5" stroke-opacity=".45"/><ellipse cx="10" cy="10" rx="2.6" ry="6.4" transform="rotate(40 10 10)" stroke="currentColor" stroke-width="1.6"/><circle cx="10" cy="10" r="1.3" fill="currentColor"/></svg>',
    presbyopia: '<svg viewBox="0 0 20 20" width="18" height="18" fill="none"><path d="M3 5.6c2.3-.9 4.6-.9 7 .2 2.4-1.1 4.7-1.1 7-.2v9.2c-2.3-.9-4.6-.9-7 .2-2.4-1.1-4.7-1.1-7-.2V5.6Z" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"/><path d="M10 5.8v9.2" stroke="currentColor" stroke-width="1.4"/></svg>',
    cataract: '<svg viewBox="0 0 20 20" width="18" height="18" fill="none"><circle cx="10" cy="10" r="7.2" stroke="currentColor" stroke-width="1.5"/><circle cx="10" cy="10" r="3" fill="currentColor" fill-opacity=".3"/><path d="M5.8 8.2c2 .8 2.8 2.6 2.2 4.7M13 4.9c.7 1.4 1.6 2.1 2.7 2.3" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-opacity=".75"/></svg>',
    glaucoma: '<svg viewBox="0 0 20 20" width="18" height="18" fill="none"><circle cx="10" cy="10" r="7.2" stroke="currentColor" stroke-width="1.5" stroke-dasharray="2.1 2.5"/><circle cx="10" cy="10" r="3.2" stroke="currentColor" stroke-width="1.6"/><circle cx="10" cy="10" r="1.2" fill="currentColor"/></svg>',
    amd: '<svg viewBox="0 0 20 20" width="18" height="18" fill="none"><circle cx="10" cy="10" r="7.2" stroke="currentColor" stroke-width="1.5"/><circle cx="10" cy="10" r="3.6" fill="currentColor" fill-opacity=".28"/><path d="M6.8 10c1-1.5 2.1-1.5 3.2 0s2.2 1.5 3.2 0" stroke="currentColor" stroke-width="1.35" stroke-linecap="round"/></svg>',
    floaters: '<svg viewBox="0 0 20 20" width="18" height="18" fill="none"><path d="M3.5 7.2c2-1.7 3.8.7 5.8-1s3.5-.5 5.8 1.1M5.8 13.4c1.4-1.5 2.7-2.2 3.7-.8s2.7 1.3 4.5-.2" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/><circle cx="13.6" cy="6.8" r="1.4" fill="currentColor" fill-opacity=".55"/><circle cx="6" cy="15.4" r="1" fill="currentColor" fill-opacity=".45"/></svg>',
    color: '<svg viewBox="0 0 20 20" width="18" height="18" fill="none"><circle cx="7.8" cy="7.8" r="4.2" stroke="currentColor" stroke-width="1.5"/><circle cx="12.2" cy="7.8" r="4.2" stroke="currentColor" stroke-width="1.5" stroke-opacity=".68"/><circle cx="10" cy="11.9" r="4.2" stroke="currentColor" stroke-width="1.5" stroke-opacity=".42"/></svg>',
  };

  const SAMPLE_NAMES = {
    'night-street': 'Вечерняя улица',
    'reading-page': 'Страница текста',
    balloon: 'Воздушные шары',
  };

  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));

  let DEFAULTS = { ...FALLBACK_DEFAULTS };
  let limits = { ...FALLBACK_LIMITS };
  let presets = [];
  let state = { ...FALLBACK_DEFAULTS };

  const runtime = {
    previewObjectUrl: null,
    previewBlob: null,
    fullBlob: null,
    currentName: '',
    currentImage: null,
    activeRequest: null,
    requestSeq: 0,
    debounceTimer: null,
    lastMeta: null,
    splitPct: 50,
    loadingImage: false,
    codeKey: 'curl',
  };

  // ---------------------------------------------------------------------
  // Formatting helpers
  // ---------------------------------------------------------------------

  const fmtSigned = (value, digits = 2) => {
    const n = Number(value) || 0;
    const absolute = Math.abs(n).toFixed(digits);
    if (n > 0) return `+${absolute}`;
    if (n < 0) return `${MINUS}${absolute}`;
    return absolute;
  };
  const fmtUnsigned = (value, digits = 2) => Math.abs(Number(value) || 0).toFixed(digits);
  const pluralRu = (n, forms) => {
    const abs = Math.abs(Math.round(n)) % 100;
    const last = abs % 10;
    if (abs > 10 && abs < 20) return forms[2];
    if (last > 1 && last < 5) return forms[1];
    if (last === 1) return forms[0];
    return forms[2];
  };
  const formatBytes = (bytes) => {
    if (!Number.isFinite(bytes)) return '';
    if (bytes < 1024) return `${bytes} Б`;
    if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} КБ`;
    return `${(bytes / (1024 * 1024)).toFixed(1).replace('.', ',')} МБ`;
  };
  const formatMs = (value) => {
    const n = Number(value) || 0;
    return n >= 1000 ? `${(n / 1000).toFixed(2).replace('.', ',')} с` : `${Math.round(n)} мс`;
  };
  const formatDistance = (meters) => {
    if (meters == null) return 'вдаль';
    const m = Number(meters);
    if (m < 1) return `${Math.round(m * 100)} см`;
    return `${Number.isInteger(m) ? m : m.toFixed(1).replace('.', ',')} м`;
  };
  const clamp = (value, min, max) => Math.min(max, Math.max(min, value));

  const formatOutput = (key, value) => {
    switch (key) {
      case 'sphere_d':
      case 'cylinder_d':
        return `${fmtSigned(value, 2)} D`;
      case 'axis_deg':
        return `${Math.round(Number(value))}°`;
      case 'age_years': {
        const age = Math.round(Number(value));
        return `${age} ${pluralRu(age, ['год', 'года', 'лет'])}`;
      }
      case 'pupil_mm':
        return `${Number(value).toFixed(1)} мм`;
      case 'field_of_view_deg':
        return `${Math.round(Number(value))}°`;
      case 'color_deficiency_severity':
        return `${Math.round(Number(value) * 100)}%`;
      default:
        return `${Math.round(Number(value))}%`;
    }
  };

  const accommodationForAge = (age) => clamp(18.5 - 0.3 * Number(age), 0, 16);

  // ---------------------------------------------------------------------
  // UI <-> state
  // ---------------------------------------------------------------------

  function updateRangeVisual(input) {
    const min = Number(input.min);
    const max = Number(input.max);
    const value = Number(input.value);
    const span = max - min || 1;
    const pct = ((value - min) / span) * 100;
    const key = input.dataset.slider;
    if (BIPOLAR_KEYS.has(key)) {
      const zero = ((0 - min) / span) * 100;
      input.style.setProperty('--a', `${Math.min(zero, pct).toFixed(2)}%`);
      input.style.setProperty('--b', `${Math.max(zero, pct).toFixed(2)}%`);
    } else {
      input.style.setProperty('--a', '0%');
      input.style.setProperty('--b', `${pct.toFixed(2)}%`);
    }
  }

  function syncUI(options = {}) {
    const { skipActive = false } = options;
    const active = document.activeElement;

    $$('[data-slider]').forEach((input) => {
      const key = input.dataset.slider;
      if (!(key in state) || state[key] == null) return;
      if (!(skipActive && input === active)) {
        input.value = String(state[key]);
      }
      updateRangeVisual(input);
    });

    $$('[data-number]').forEach((input) => {
      const key = input.dataset.number;
      if (!(key in state) || state[key] == null) return;
      if (!(skipActive && input === active)) {
        input.value = String(state[key]);
      }
    });

    $$('[data-select]').forEach((select) => {
      const key = select.dataset.select;
      if (!(key in state)) return;
      if (skipActive && select === active) return;
      select.value = state[key] == null ? 'inf' : String(state[key]);
    });

    $$('[data-out]').forEach((out) => {
      const key = out.dataset.out;
      if (key in state) out.textContent = formatOutput(key, state[key]);
    });

    // Sphere hint
    const tag = $('#sphereTag');
    if (tag) {
      const sphere = Number(state.sphere_d);
      tag.classList.remove('is-minus', 'is-plus');
      if (sphere < -0.001) {
        tag.textContent = 'близорукость';
        tag.classList.add('is-minus');
      } else if (sphere > 0.001) {
        tag.textContent = 'дальнозоркость';
        tag.classList.add('is-plus');
      } else {
        tag.textContent = 'эмметропия';
      }
    }

    // Axis is only meaningful with a non-zero cylinder.
    const hasCylinder = Math.abs(Number(state.cylinder_d)) > 0.0001;
    const axisWrap = $('#axisFields');
    if (axisWrap) axisWrap.classList.toggle('is-disabled', !hasCylinder);
    const axisRange = $('#axisRange');
    const axisNumber = $('#axisNumber');
    if (axisRange) axisRange.disabled = !hasCylinder;
    if (axisNumber) axisNumber.disabled = !hasCylinder;
    const dial = $('#axisDial');
    if (dial) dial.style.setProperty('--axis', String(Number(state.axis_deg) || 0));

    // Accommodation hint
    const hint = $('#accomHint');
    if (hint) {
      if (state.accommodation_amplitude_d != null) {
        hint.textContent = `Запас аккомодации задан вручную: ${Number(state.accommodation_amplitude_d).toFixed(1)} D`;
      } else {
        hint.textContent = `Запас аккомодации ≈ ${accommodationForAge(state.age_years).toFixed(1)} D`;
      }
    }

    // Colour-vision severity
    const colourOff = state.color_deficiency === 'none';
    const colourField = $('#colorSeverityField');
    if (colourField) colourField.classList.toggle('is-disabled', colourOff);
    const colourRange = $('#colorSevRange');
    if (colourRange) colourRange.disabled = colourOff;

    // Badges
    const setBadge = (key, active, text) => {
      const badge = $(`[data-badge="${key}"]`);
      if (!badge) return;
      badge.textContent = text;
      badge.classList.toggle('is-active', active);
    };
    ['cataract', 'glaucoma', 'amd', 'floaters'].forEach((key) => {
      const value = Number(state[key]) || 0;
      setBadge(key, value > 0, value > 0 ? `${Math.round(value)}%` : 'выкл');
    });
    if (state.color_deficiency === 'none') {
      setBadge('color_deficiency', false, 'выкл');
    } else {
      setBadge(
        'color_deficiency',
        Number(state.color_deficiency_severity) > 0,
        `${CVD_SHORT[state.color_deficiency] || state.color_deficiency} · ${Math.round(Number(state.color_deficiency_severity) * 100)}%`
      );
    }

    // Download label
    const label = $('#downloadLabel');
    const formatSelect = $('#downloadFormat');
    if (label && formatSelect) label.textContent = `Скачать ${formatSelect.value.toUpperCase()}`;

    markActivePreset();
  }

  function markActivePreset() {
    let activeId = null;
    for (const preset of presets) {
      if (paramsEqual(state, preset.params)) {
        activeId = preset.id;
        break;
      }
    }
    $$('.preset-btn').forEach((btn) => {
      btn.classList.toggle('is-active', btn.dataset.presetId === activeId);
      btn.setAttribute('aria-pressed', btn.dataset.presetId === activeId ? 'true' : 'false');
    });
  }

  function paramsEqual(a, b) {
    return Object.keys(DEFAULTS).every((key) => {
      const x = a[key];
      const y = b[key];
      if (typeof x === 'number' && typeof y === 'number') return Math.abs(x - y) < 1e-6;
      if ((x == null) !== (y == null)) return false;
      if (x == null && y == null) return true;
      return String(x) === String(y);
    });
  }

  function extractParams() {
    return { ...state };
  }

  function openRelevantAccordions() {
    $$('details.impairment').forEach((details) => {
      const kind = details.dataset.impairment;
      let open = false;
      if (kind === 'color') open = state.color_deficiency !== 'none';
      else if (kind === 'cataract') open = Number(state.cataract) > 0;
      else if (kind === 'glaucoma') open = Number(state.glaucoma) > 0;
      else if (kind === 'amd') open = Number(state.amd) > 0;
      else if (kind === 'floaters') open = Number(state.floaters) > 0;
      details.open = open;
    });
  }

  function applyPreset(preset) {
    if (!preset || !preset.params) return;
    state = { ...DEFAULTS, ...preset.params };
    openRelevantAccordions();
    syncUI();
    scheduleSimulate(0);
  }

  function resetAll() {
    state = { ...DEFAULTS };
    $$('details.impairment').forEach((details) => {
      details.open = false;
    });
    syncUI();
    scheduleSimulate(0);
  }

  // ---------------------------------------------------------------------
  // Presets
  // ---------------------------------------------------------------------

  function renderPresets() {
    const wrap = $('#presets');
    if (!wrap) return;
    wrap.innerHTML = '';
    if (!presets.length) {
      const span = document.createElement('span');
      span.className = 'presets-loading';
      span.textContent = 'Пресеты недоступны: сервер не отвечает.';
      wrap.append(span);
      return;
    }
    presets.forEach((preset) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'preset-btn';
      btn.dataset.presetId = preset.id;
      btn.title = `${preset.title} — ${preset.note}`;
      btn.setAttribute('aria-pressed', 'false');

      const icon = document.createElement('span');
      icon.className = 'preset-icon';
      icon.setAttribute('aria-hidden', 'true');
      icon.innerHTML = PRESET_ICONS[preset.id] || PRESET_ICONS.normal;

      const text = document.createElement('span');
      text.className = 'preset-text';
      const title = document.createElement('span');
      title.className = 'preset-title';
      title.textContent = preset.title;
      const note = document.createElement('span');
      note.className = 'preset-note';
      note.textContent = preset.note;
      text.append(title, note);
      btn.append(icon, text);

      wrap.append(btn);
    });
    markActivePreset();
  }

  // ---------------------------------------------------------------------
  // Simulation requests
  // ---------------------------------------------------------------------

  function hasCachedImage() {
    return Boolean(runtime.previewBlob);
  }

  function scheduleSimulate(delay = 120) {
    if (!hasCachedImage()) return;
    window.clearTimeout(runtime.debounceTimer);
    runtime.debounceTimer = window.setTimeout(() => {
      runtime.debounceTimer = null;
      simulateNow();
    }, delay);
  }

  function setStatus(status) {
    const dot = $('#statusDot');
    if (dot) dot.dataset.state = status;
  }

  function setProcessing(visible, label) {
    const box = $('#processing');
    if (!box) return;
    box.hidden = !visible;
    if (label) $('#processingLabel').textContent = label;
    if (visible) setStatus('busy');
  }

  function showViewerError(message) {
    setProcessing(false);
    $('#errorText').textContent = message || 'Попробуйте ещё раз.';
    $('#viewerError').hidden = false;
    setStatus('error');
    $('#downloadBtn').disabled = true;
  }

  function hideViewerError() {
    $('#viewerError').hidden = true;
  }

  function extractApiError(data, status) {
    if (data && data.error && typeof data.error === 'object') {
      let message = data.error.message || `Ошибка сервера (${status}).`;
      if (Array.isArray(data.error.details) && data.error.details.length) {
        const first = data.error.details[0];
        if (first && first.message) {
          message += ` (${first.field ? `${first.field}: ` : ''}${first.message})`;
        }
      }
      return message;
    }
    if (data && data.detail) {
      if (typeof data.detail === 'string') return data.detail;
      if (Array.isArray(data.detail)) {
        return data.detail
          .map((item) => {
            const loc = Array.isArray(item.loc) ? item.loc.filter((p) => p !== 'body').join('.') : '';
            return `${loc ? `${loc}: ` : ''}${item.msg || 'некорректное значение'}`;
          })
          .join('; ');
      }
    }
    return `Сервер ответил ошибкой ${status}. Попробуйте ещё раз.`;
  }

  async function simulateNow() {
    if (!runtime.previewBlob) return;

    const seq = ++runtime.requestSeq;
    if (runtime.activeRequest) runtime.activeRequest.abort();
    const controller = new AbortController();
    runtime.activeRequest = controller;

    hideViewerError();
    setProcessing(true, 'Считаем оптику…');

    const form = new FormData();
    form.append('image', runtime.previewBlob, 'preview.jpg');
    form.append('params', JSON.stringify(extractParams()));
    form.append('response_format', 'json');
    form.append('output_format', 'jpeg');
    form.append('quality', '86');
    form.append('max_dimension', String(Math.min(1400, limits.max_dimension || 2560)));

    try {
      const response = await fetch(`${API}/simulate`, {
        method: 'POST',
        body: form,
        signal: controller.signal,
        headers: { Accept: 'application/json' },
      });
      const data = await response.json().catch(() => null);
      if (seq !== runtime.requestSeq) return;
      if (!response.ok) throw new Error(extractApiError(data, response.status));
      if (!data || !data.image || !data.image.base64) throw new Error('Сервер вернул неполный ответ.');

      const dataUrl = `data:${data.image.mime_type};base64,${data.image.base64}`;
      const probe = new Image();
      probe.decoding = 'async';
      await new Promise((resolve, reject) => {
        probe.onload = resolve;
        probe.onerror = () => reject(new Error('Сервер вернул повреждённое изображение.'));
        probe.src = dataUrl;
      });
      if (seq !== runtime.requestSeq) return;

      $('#resultImg').src = dataUrl;
      runtime.lastMeta = data.meta;
      updateInsights(data.meta);
      $('#timing').textContent = `${formatMs(data.meta.processing_ms)} · ${data.meta.output.width}×${data.meta.output.height} px`;
      $('#downloadBtn').disabled = false;
      setProcessing(false);
      if (runtime.activeRequest === controller) runtime.activeRequest = null;
      setStatus('ready');
    } catch (error) {
      if (error && error.name === 'AbortError') return;
      if (seq !== runtime.requestSeq) return;
      if (runtime.activeRequest === controller) runtime.activeRequest = null;
      showViewerError(error && error.message ? error.message : 'Не удалось обработать изображение.');
    }
  }

  // ---------------------------------------------------------------------
  // Insights
  // ---------------------------------------------------------------------

  function extrasList(params) {
    const extras = [];
    if (Number(params.cataract) > 0) {
      const kind = CATARACT_LABELS[params.cataract_type] || params.cataract_type;
      extras.push(`катаракта (${kind}, ${Math.round(params.cataract)}%)`);
    }
    if (Number(params.glaucoma) > 0) extras.push(`сужение поля зрения (${Math.round(params.glaucoma)}%)`);
    if (Number(params.amd) > 0) extras.push(`макулодистрофия (${Math.round(params.amd)}%)`);
    if (Number(params.floaters) > 0) extras.push(`плавающие помутнения (${Math.round(params.floaters)}%)`);
    if (params.color_deficiency !== 'none' && Number(params.color_deficiency_severity) > 0) {
      extras.push(
        `${CVD_LABELS[params.color_deficiency] || params.color_deficiency} (${Math.round(
          Number(params.color_deficiency_severity) * 100
        )}%)`
      );
    }
    return extras;
  }

  function buildVerdict(meta) {
    const p = meta.params;
    const o = meta.optics;
    const required = Number(o.required_accommodation_d) || 0;
    const amplitude = Number(o.accommodation_amplitude_d) || 0;
    const mean = Number(o.residual_spherical_equivalent_d) || 0;
    const cylinder = Math.abs(Number(p.cylinder_d) || 0);
    const maxPower = Number(o.max_residual_power_d) || 0;
    const distance = formatDistance(p.viewing_distance_m);
    const extras = extrasList(p);
    const parts = [];

    const refractionNormal = maxPower < 0.05 && cylinder < 0.05;
    if (refractionNormal) {
      if (!extras.length) return 'Оптика в норме: глаз видит сцену без искажений.';
      return `Рефракция в норме — изображение меняют другие эффекты: ${extras.join(', ')}.`;
    }

    if (required > amplitude + 0.05) {
      parts.push(
        `На дистанции ${distance} глазу не хватает ${(required - amplitude).toFixed(2)} D аккомодации: фокус оказывается позади сетчатки.`
      );
    } else if (required < -0.05) {
      parts.push(
        `Без очков глаз «перефокусирован» примерно на ${Math.abs(required).toFixed(2)} D: лучи сходятся перед сетчаткой${
          p.viewing_distance_m == null ? '' : ' — вблизи зрение заметно лучше, чем вдаль'
        }.`
      );
    } else if (Math.abs(mean) > 0.05) {
      parts.push(
        mean > 0
          ? `Остаточный дефокус ${mean.toFixed(2)} D собирает фокус перед сетчаткой.`
          : `Остаточный дефокус ${Math.abs(mean).toFixed(2)} D не доводит фокус до сетчатки.`
      );
    } else if (Number(p.sphere_d) > 0.05) {
      parts.push(
        'Дальнозоркость скрыта за счёт аккомодации: вдали глаз справляется, но при усталости или взгляде вблизи резкость может падать.'
      );
    } else {
      parts.push('Аккомодации хватает: сферический фокус собирается на сетчатке.');
    }

    if (cylinder > 0.05) {
      parts.push(
        `Цилиндр ${fmtSigned(p.cylinder_d, 2)} D по оси ${Math.round(p.axis_deg)}° не скомпенсирован: меридианы дают разную резкость.`
      );
    }
    if (extras.length) parts.push(`Дополнительно: ${extras.join(', ')}.`);
    return parts.join(' ');
  }

  function updateInsights(meta) {
    const p = meta.params;
    const o = meta.optics;
    const mean = Number(o.residual_spherical_equivalent_d) || 0;
    const astigmatism = Math.abs(Number(o.residual_astigmatism_d) || 0);
    const used = Number(o.accommodation_used_d) || 0;
    const amplitude = Number(o.accommodation_amplitude_d) || 0;
    const cards = [
      {
        label: 'Остаточный дефокус',
        value: `${fmtSigned(mean, 2)} D`,
        note: mean > 0.05 ? 'фокус перед сетчаткой' : mean < -0.05 ? 'фокус за сетчаткой' : 'сбалансирован',
        warn: Math.abs(mean) > 0.5,
      },
      {
        label: 'Астигматизм',
        value: `${astigmatism.toFixed(2)} D`,
        note: astigmatism > 0.05 ? 'меридианы разной силы' : 'меридианы равны',
        warn: astigmatism > 0.5,
      },
      {
        label: 'Аккомодация',
        value: `${used.toFixed(2)} D`,
        note: `запас ${amplitude.toFixed(1)} D`,
        warn: false,
      },
      {
        label: 'Зрачок',
        value: `${Number(p.pupil_mm).toFixed(1)} мм`,
        note: `поле кадра ${Math.round(p.field_of_view_deg)}°`,
        warn: false,
      },
    ];

    const metrics = $('#metrics');
    metrics.innerHTML = '';
    cards.forEach((card) => {
      const cell = document.createElement('div');
      cell.className = `metric${card.warn ? ' is-warn' : ''}`;
      const label = document.createElement('span');
      label.className = 'metric-label';
      label.textContent = card.label;
      const value = document.createElement('strong');
      value.className = 'metric-value';
      value.textContent = card.value;
      const note = document.createElement('span');
      note.className = 'metric-note';
      note.textContent = card.note;
      cell.append(label, value, note);
      metrics.append(cell);
    });

    const verdict = $('#verdict');
    verdict.textContent = buildVerdict(meta);
    verdict.classList.remove('is-fresh');
    void verdict.offsetWidth;
    verdict.classList.add('is-fresh');
    $('#insights').hidden = false;
  }

  // ---------------------------------------------------------------------
  // Image preparation & display
  // ---------------------------------------------------------------------

  function loadHtmlImage(url) {
    return new Promise((resolve, reject) => {
      const img = new Image();
      img.decoding = 'async';
      img.onload = () => resolve(img);
      img.onerror = () =>
        reject(
          new Error(
            'Не удалось открыть изображение. Убедитесь, что это JPEG, PNG, WebP или BMP и файл не повреждён.'
          )
        );
      img.src = url;
    });
  }

  function rasterize(img, fullW, fullH, maxSide, quality) {
    const scale = Math.min(1, maxSide / Math.max(fullW, fullH));
    const width = Math.max(1, Math.round(fullW * scale));
    const height = Math.max(1, Math.round(fullH * scale));
    const canvas = document.createElement('canvas');
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext('2d');
    if (!ctx) return Promise.reject(new Error('Браузер не поддерживает обработку изображений на canvas.'));
    ctx.imageSmoothingEnabled = true;
    ctx.imageSmoothingQuality = 'high';
    ctx.fillStyle = '#ffffff';
    ctx.fillRect(0, 0, width, height);
    ctx.drawImage(img, 0, 0, width, height);
    return new Promise((resolve, reject) => {
      canvas.toBlob(
        (blob) => (blob ? resolve(blob) : reject(new Error('Не удалось подготовить изображение.'))),
        'image/jpeg',
        quality
      );
    });
  }

  async function prepareImage(blob) {
    const url = URL.createObjectURL(blob);
    let img;
    try {
      img = await loadHtmlImage(url);
    } finally {
      URL.revokeObjectURL(url);
    }
    const width = img.naturalWidth || img.width;
    const height = img.naturalHeight || img.height;
    if (!width || !height) throw new Error('Не удалось определить размеры изображения.');
    if (width * height > 150_000_000) throw new Error('Слишком большое изображение по числу пикселей.');

    const cap = Math.min(2560, limits.max_dimension || 2560);
    const scale = Math.min(1, cap / Math.max(width, height));
    const fullW = Math.max(1, Math.round(width * scale));
    const fullH = Math.max(1, Math.round(height * scale));

    const [previewBlob, fullBlob] = await Promise.all([
      rasterize(img, fullW, fullH, 1400, 0.9),
      rasterize(img, fullW, fullH, cap, 0.94),
    ]);
    return { previewBlob, fullBlob, width: fullW, height: fullH, sourceWidth: width, sourceHeight: height };
  }

  function showPrepared(prepared, name) {
    if (runtime.activeRequest) runtime.activeRequest.abort();
    runtime.activeRequest = null;
    runtime.requestSeq += 1;
    window.clearTimeout(runtime.debounceTimer);
    runtime.debounceTimer = null;

    if (runtime.previewObjectUrl) URL.revokeObjectURL(runtime.previewObjectUrl);
    runtime.previewObjectUrl = URL.createObjectURL(prepared.previewBlob);
    runtime.previewBlob = prepared.previewBlob;
    runtime.fullBlob = prepared.fullBlob;
    runtime.currentName = name;
    runtime.currentImage = prepared;
    runtime.lastMeta = null;

    $('#fileName').textContent = name;
    const dims =
      `${prepared.width}×${prepared.height} px` +
      (prepared.sourceWidth !== prepared.width ? ` · исходник ${prepared.sourceWidth}×${prepared.sourceHeight}` : '');
    $('#fileSub').textContent = `${dims} · ${formatBytes(prepared.fullBlob.size)}`;

    const original = $('#originalImg');
    const result = $('#resultImg');
    original.src = runtime.previewObjectUrl;
    result.src = runtime.previewObjectUrl;

    $('#viewer').dataset.state = 'ready';
    $('#dropzone').hidden = true;
    $('#stage').hidden = false;
    $('#changeBtn').hidden = false;
    const workspaceTop = $('#workspaceTop');
    if (workspaceTop) workspaceTop.classList.add('has-image');
    revealWorkspaceOnSmallScreens();
    $('#viewerError').hidden = true;
    $('#insights').hidden = true;
    $('#metrics').innerHTML = '';
    $('#verdict').textContent = '';
    $('#timing').textContent = '—';
    $('#downloadBtn').disabled = true;
    setSplit(50);
    setStatus('busy');
    simulateNow();
  }

  function revealWorkspaceOnSmallScreens() {
    if (!window.matchMedia('(max-width: 1024px)').matches) return;
    const top = $('#workspaceTop');
    if (!top) return;
    const isPhone = window.matchMedia('(max-width: 760px)').matches;
    const dockOffset = isPhone ? 62 : 72;
    const rect = top.getBoundingClientRect();
    // Only jump when the preview was pushed off-screen (e.g. the demo chip
    // was tapped at the bottom of the tall empty dropzone).
    if (rect.top < dockOffset - 6 || rect.top > window.innerHeight * 0.5) {
      const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
      window.scrollTo({
        top: Math.max(0, window.scrollY + rect.top - dockOffset),
        behavior: reduceMotion ? 'auto' : 'smooth',
      });
    }
  }

  function validateFile(file) {
    if (!file) return 'Файл не выбран.';
    if (file.size > RAW_LIMIT_BYTES) {
      return `Файл слишком большой (${formatBytes(file.size)}). Максимум для загрузки — 40 МБ.`;
    }
    const type = String(file.type || '').toLowerCase();
    if (type === 'image/svg+xml') {
      return 'SVG не поддерживается для загрузки. Используйте JPEG, PNG, WebP или BMP.';
    }
    if (type && !ALLOWED_TYPES.has(type)) {
      return 'Неподдерживаемый формат файла. Нужен JPEG, PNG, WebP или BMP.';
    }
    return null;
  }

  function setUploadBusy(busy) {
    runtime.loadingImage = busy;
    $$('.sample-chip').forEach((btn) => {
      btn.disabled = busy;
    });
    const pick = $('#pickBtn');
    if (pick) pick.disabled = busy;
  }

  async function loadUserFile(file) {
    const problem = validateFile(file);
    if (problem) {
      showToast(problem, 'error');
      return;
    }
    if (runtime.loadingImage) return;
    setUploadBusy(true);
    if (hasCachedImage()) setProcessing(true, 'Готовим фото…');
    try {
      const prepared = await prepareImage(file);
      showPrepared(prepared, file.name || 'Фотография');
    } catch (error) {
      if (hasCachedImage()) {
        setProcessing(false);
        setStatus(runtime.lastMeta ? 'ready' : 'idle');
      }
      showToast(error && error.message ? error.message : 'Не удалось открыть изображение.', 'error');
    } finally {
      setUploadBusy(false);
    }
  }

  async function loadSample(sampleId) {
    if (runtime.loadingImage) return;
    setUploadBusy(true);
    try {
      const response = await fetch(`/static/samples/${sampleId}.svg`);
      if (!response.ok) throw new Error('Демо-сцена не найдена на сервере.');
      const svgBlob = await response.blob();
      const prepared = await prepareImage(svgBlob);
      showPrepared(prepared, `${SAMPLE_NAMES[sampleId] || 'Демо'} · демо`);
    } catch (error) {
      if (hasCachedImage()) {
        setProcessing(false);
        setStatus(runtime.lastMeta ? 'ready' : 'idle');
      }
      showToast(error && error.message ? error.message : 'Не удалось загрузить демо-сцену.', 'error');
    } finally {
      setUploadBusy(false);
    }
  }

  // ---------------------------------------------------------------------
  // Split comparison
  // ---------------------------------------------------------------------

  function setSplit(percent) {
    const pct = clamp(Number(percent) || 0, 0, 100);
    runtime.splitPct = pct;
    const stage = $('#stage');
    if (!stage) return;
    stage.style.setProperty('--split', `${pct}%`);
    const handle = $('#splitHandle');
    if (handle) handle.setAttribute('aria-valuenow', String(Math.round(pct)));
    const before = $('#labelBefore');
    const after = $('#labelAfter');
    if (before) before.classList.toggle('is-hidden', pct < 10);
    if (after) after.classList.toggle('is-hidden', pct > 90);
  }

  function setupSplit() {
    const stage = $('#stage');
    const handle = $('#splitHandle');
    if (!stage || !handle) return;
    let dragging = false;
    let pointerId = null;

    const percentFromEvent = (event) => {
      const rect = stage.getBoundingClientRect();
      if (!rect.width) return 50;
      return ((event.clientX - rect.left) / rect.width) * 100;
    };

    stage.addEventListener('pointerdown', (event) => {
      if ($('#viewer').dataset.state !== 'ready') return;
      // Interactive overlays (e.g. the retry button) must receive normal clicks.
      if (event.target.closest('button, a, input, select, textarea, label, .viewer-error')) return;
      if (event.pointerType === 'mouse' && event.button !== 0) return;
      dragging = true;
      pointerId = event.pointerId;
      try {
        stage.setPointerCapture(pointerId);
      } catch (_) {
        /* pointer capture may be unavailable; dragging still works inside the stage */
      }
      setSplit(percentFromEvent(event));
      handle.focus({ preventScroll: true });
      event.preventDefault();
    });
    stage.addEventListener('pointermove', (event) => {
      if (!dragging || event.pointerId !== pointerId) return;
      setSplit(percentFromEvent(event));
      event.preventDefault();
    });
    const endDrag = (event) => {
      if (!dragging) return;
      if (event && event.pointerId != null && event.pointerId !== pointerId) return;
      dragging = false;
      pointerId = null;
    };
    stage.addEventListener('pointerup', endDrag);
    stage.addEventListener('pointercancel', endDrag);
    stage.addEventListener('lostpointercapture', endDrag);

    handle.addEventListener('keydown', (event) => {
      const steps = { ArrowLeft: -2, ArrowRight: 2, ArrowDown: -2, ArrowUp: 2, PageDown: -10, PageUp: 10 };
      if (event.key in steps) {
        event.preventDefault();
        setSplit(runtime.splitPct + steps[event.key] * (event.shiftKey ? 5 : 1));
      } else if (event.key === 'Home') {
        event.preventDefault();
        setSplit(0);
      } else if (event.key === 'End') {
        event.preventDefault();
        setSplit(100);
      }
    });
  }

  // ---------------------------------------------------------------------
  // Download
  // ---------------------------------------------------------------------

  async function downloadResult() {
    if (!runtime.fullBlob) return;
    const button = $('#downloadBtn');
    const label = $('#downloadLabel');
    const formatSelect = $('#downloadFormat');
    const format = formatSelect.value === 'jpeg' ? 'jpeg' : 'png';
    const originalLabel = label.textContent;
    button.disabled = true;
    label.textContent = 'Готовим файл…';

    try {
      const form = new FormData();
      form.append('image', runtime.fullBlob, 'image.jpg');
      form.append('params', JSON.stringify(extractParams()));
      form.append('response_format', 'image');
      form.append('output_format', format);
      form.append('quality', '92');
      form.append('max_dimension', String(Math.min(2560, limits.max_dimension || 2560)));

      const response = await fetch(`${API}/simulate`, { method: 'POST', body: form });
      if (!response.ok) {
        const data = await response.json().catch(() => null);
        throw new Error(extractApiError(data, response.status));
      }
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const baseName =
        (runtime.currentName || 'photo')
          .replace(/\.[^.]+$/, '')
          .replace(/[^\p{L}\p{N}_-]+/gu, '-')
          .replace(/^-+|-+$/g, '')
          .slice(0, 48) || 'photo';
      const link = document.createElement('a');
      link.href = url;
      link.download = `apertura-${baseName}.${format === 'png' ? 'png' : 'jpg'}`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 5000);
      showToast('Файл готов — проверьте загрузки браузера.', 'success');
    } catch (error) {
      showToast(error && error.message ? error.message : 'Не удалось подготовить файл.', 'error');
    } finally {
      button.disabled = !runtime.lastMeta;
      label.textContent = originalLabel;
    }
  }

  // ---------------------------------------------------------------------
  // Toasts
  // ---------------------------------------------------------------------

  function showToast(message, type = 'info') {
    const container = $('#toasts');
    if (!container) return;
    const toast = document.createElement('div');
    toast.className = `toast toast-${type}`;
    toast.setAttribute('role', type === 'error' ? 'alert' : 'status');
    toast.textContent = message;
    container.append(toast);
    const remove = () => {
      toast.classList.add('is-leaving');
      window.setTimeout(() => toast.remove(), 220);
    };
    window.setTimeout(remove, type === 'error' ? 5600 : 3600);
    toast.addEventListener('click', remove);
  }

  // ---------------------------------------------------------------------
  // API docs samples
  // ---------------------------------------------------------------------

  function buildCodeSamples() {
    const base = window.location.origin;
    return {
      curl: `# 1. Multipart-запрос → готовое изображение
curl -X POST "${base}/api/v1/simulate" \\
  -F "image=@photo.jpg" \\
  -F 'params={"sphere_d": -3.0, "cylinder_d": -1.5, "axis_deg": 180, "pupil_mm": 4.0}' \\
  -F "output_format=jpeg" \\
  -F "max_dimension=1600" \\
  -o result.jpg

# 2. JSON-ответ: base64-картинка + метаданные расчёта
curl -X POST "${base}/api/v1/simulate" \\
  -F "image=@photo.jpg" \\
  -F 'params={"sphere_d": -3.0}' \\
  -F "response_format=json" \\
  -o result.json`,
      python: `import base64
import json
import requests

BASE = "${base}"

with open("photo.jpg", "rb") as file:
    response = requests.post(
        f"{BASE}/api/v1/simulate",
        files={"image": ("photo.jpg", file, "image/jpeg")},
        data={
            "params": json.dumps({
                "sphere_d": -3.0,
                "cylinder_d": -1.5,
                "axis_deg": 180,
                "pupil_mm": 4.0,
                "cataract": 25,
            }),
            "response_format": "json",
            "output_format": "jpeg",
            "quality": 88,
        },
        timeout=60,
    )

response.raise_for_status()
payload = response.json()

with open("result.jpg", "wb") as out:
    out.write(base64.b64decode(payload["image"]["base64"]))

print(payload["meta"]["optics"]["max_residual_power_d"], "D")`,
      json: `import base64
import requests

BASE = "${base}"

with open("photo.jpg", "rb") as file:
    image_b64 = base64.b64encode(file.read()).decode("ascii")

response = requests.post(
    f"{BASE}/api/v1/simulate/base64",
    json={
        "image_base64": image_b64,
        "params": {"sphere_d": -3.0, "axis_deg": 0},
        "output": {"format": "jpeg", "quality": 88, "max_dimension": 1600},
    },
    timeout=60,
)
response.raise_for_status()
payload = response.json()

with open("result.jpg", "wb") as out:
    out.write(base64.b64decode(payload["image"]["base64"]))

print(payload["meta"]["output"], payload["meta"]["processing_ms"], "ms")`,
      meta: `{
  "request_id": "a1b2c3d4e5f6",
  "image": {
    "mime_type": "image/jpeg",
    "base64": "/9j/4AAQSkZJRgABAQ...",
    "width": 1600,
    "height": 1067,
    "bytes": 184320
  },
  "meta": {
    "schema_version": "1.0",
    "engine": "aperture-wave-optics-v1",
    "input": {
      "source_format": "JPEG",
      "original_width": 4000, "original_height": 2667,
      "processed_width": 1600, "processed_height": 1067
    },
    "output": {
      "format": "jpeg", "mime_type": "image/jpeg",
      "width": 1600, "height": 1067, "bytes": 184320, "quality": 88
    },
    "params": {
      "sphere_d": -3.0, "cylinder_d": 0.0, "axis_deg": 0.0,
      "viewing_distance_m": null, "age_years": 30.0, "pupil_mm": 4.0,
      "field_of_view_deg": 45.0, "...": "остальные поля"
    },
    "optics": {
      "required_accommodation_d": -3.0,
      "accommodation_amplitude_d": 9.5,
      "accommodation_used_d": 0.0,
      "residual_axis_meridian_d": 3.0,
      "residual_perp_meridian_d": 3.0,
      "residual_spherical_equivalent_d": 3.0,
      "residual_astigmatism_d": 0.0,
      "max_residual_power_d": 3.0,
      "psf_model": "wave",
      "psf_grid": [180, 180],
      "psf_angle_per_pixel_rad": 0.000115,
      "kernel_size_px": [31, 31],
      "pixel_angle_rad": 0.000561,
      "pupil_mm": 4.0
    },
    "effects": {
      "applied": ["optics"],
      "cataract": {"severity": 0.0, "type": "nuclear"},
      "...": "glaucoma, amd, floaters, color_deficiency"
    },
    "processing_ms": 214.7,
    "request_id": "a1b2c3d4e5f6",
    "disclaimer": "Упрощённая образовательная симуляция; ..."
  }
}`,
    };
  }

  let CODE_SAMPLES = {};

  function showCodeTab(key) {
    const block = $('#codeBlock');
    if (!block) return;
    if (!(key in CODE_SAMPLES)) key = 'curl';
    runtime.codeKey = key;
    block.textContent = CODE_SAMPLES[key];
    $$('.code-tab').forEach((tab) => {
      const active = tab.dataset.codeTab === key;
      tab.classList.toggle('is-active', active);
      tab.setAttribute('aria-selected', active ? 'true' : 'false');
    });
    const copyBtn = $('#copyCodeBtn');
    if (copyBtn) {
      const span = copyBtn.querySelector('span');
      if (span) span.textContent = 'Копировать';
      copyBtn.classList.remove('is-copied');
    }
  }

  function updateApiExamples() {
    CODE_SAMPLES = buildCodeSamples();
    $$('.js-origin').forEach((node) => {
      node.textContent = window.location.origin;
    });
    showCodeTab(runtime.codeKey);
  }

  async function copyCurrentCode() {
    const text = CODE_SAMPLES[runtime.codeKey] || '';
    let ok = false;
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
        ok = true;
      }
    } catch (_) {
      ok = false;
    }
    if (!ok) {
      const area = document.createElement('textarea');
      area.value = text;
      area.setAttribute('readonly', '');
      area.style.position = 'fixed';
      area.style.opacity = '0';
      document.body.appendChild(area);
      area.select();
      try {
        ok = document.execCommand('copy');
      } catch (_) {
        ok = false;
      }
      area.remove();
    }
    const button = $('#copyCodeBtn');
    if (button) {
      const span = button.querySelector('span');
      if (span) span.textContent = ok ? 'Скопировано' : 'Не удалось';
      button.classList.toggle('is-copied', ok);
      window.setTimeout(() => {
        if (span) span.textContent = 'Копировать';
        button.classList.remove('is-copied');
      }, 1800);
    }
    if (!ok) showToast('Не удалось скопировать. Выделите код вручную.', 'error');
  }

  // ---------------------------------------------------------------------
  // Event wiring
  // ---------------------------------------------------------------------

  function bindControls() {
    $$('[data-slider]').forEach((input) => {
      input.addEventListener('input', () => {
        const key = input.dataset.slider;
        let value = Number(input.value);
        if (!Number.isFinite(value)) return;
        value = Math.round(value * 100) / 100;
        state[key] = value;
        syncUI({ skipActive: true });
        scheduleSimulate(110);
      });
      input.addEventListener('change', () => {
        scheduleSimulate(0);
      });
    });

    $$('[data-number]').forEach((input) => {
      const commit = () => {
        const key = input.dataset.number;
        const rule = FIELD_RULES[key];
        if (!rule) return;
        const raw = String(input.value).trim();
        let value = raw === '' ? Number.NaN : Number(raw.replace(',', '.'));
        if (!Number.isFinite(value)) value = state[key];
        value = clamp(value, rule.min, rule.max);
        if (rule.step) value = Math.round(value / rule.step) * rule.step;
        value = Math.round(value * 100) / 100;
        state[key] = value;
        input.value = String(value);
        syncUI();
        scheduleSimulate(0);
      };
      input.addEventListener('change', commit);
      input.addEventListener('keydown', (event) => {
        if (event.key === 'Enter') {
          event.preventDefault();
          input.blur();
        }
      });
    });

    $$('[data-select]').forEach((select) => {
      select.addEventListener('change', () => {
        const key = select.dataset.select;
        let value = select.value;
        if (key === 'viewing_distance_m') {
          value = value === 'inf' ? null : Number(value);
        }
        if (key === 'color_deficiency') {
          value = select.value;
          if (value !== 'none' && Number(state.color_deficiency_severity) <= 0.001) {
            state.color_deficiency_severity = 0.7;
          }
        }
        state[key] = value;
        syncUI({ skipActive: true });
        scheduleSimulate(0);
      });
    });

    const presetsWrap = $('#presets');
    if (presetsWrap) {
      presetsWrap.addEventListener('click', (event) => {
        const button = event.target.closest('[data-preset-id]');
        if (!button) return;
        const preset = presets.find((item) => item.id === button.dataset.presetId);
        if (preset) applyPreset(preset);
      });
    }

    const resetBtn = $('#resetBtn');
    if (resetBtn) resetBtn.addEventListener('click', resetAll);
  }

  function bindViewer() {
    const fileInput = $('#fileInput');
    const pickBtn = $('#pickBtn');
    const changeBtn = $('#changeBtn');
    const downloadBtn = $('#downloadBtn');
    const formatSelect = $('#downloadFormat');
    const retryBtn = $('#retryBtn');

    const openPicker = () => {
      if (runtime.loadingImage) return;
      fileInput.click();
    };
    if (pickBtn) pickBtn.addEventListener('click', openPicker);
    if (changeBtn) changeBtn.addEventListener('click', openPicker);
    if (fileInput) {
      fileInput.addEventListener('change', () => {
        const file = fileInput.files && fileInput.files[0];
        fileInput.value = '';
        if (file) loadUserFile(file);
      });
    }
    if (downloadBtn) downloadBtn.addEventListener('click', downloadResult);
    if (formatSelect) {
      formatSelect.addEventListener('change', () => {
        const label = $('#downloadLabel');
        if (label) label.textContent = `Скачать ${formatSelect.value.toUpperCase()}`;
      });
    }
    if (retryBtn) {
      retryBtn.addEventListener('click', () => {
        hideViewerError();
        simulateNow();
      });
    }

    $$('.sample-chip').forEach((chip) => {
      chip.addEventListener('click', () => loadSample(chip.dataset.sample));
    });

    // Drag & drop
    const workspace = $('#workspace');
    const viewer = $('#viewer');
    if (!workspace || !viewer) return;
    const hasFiles = (event) =>
      Boolean(event.dataTransfer && Array.from(event.dataTransfer.types || []).includes('Files'));
    let dragDepth = 0;

    workspace.addEventListener('dragenter', (event) => {
      if (!hasFiles(event)) return;
      event.preventDefault();
      dragDepth += 1;
      viewer.classList.add('is-dragover');
    });
    workspace.addEventListener('dragover', (event) => {
      if (!hasFiles(event)) return;
      event.preventDefault();
      event.dataTransfer.dropEffect = 'copy';
      viewer.classList.add('is-dragover');
    });
    workspace.addEventListener('dragleave', (event) => {
      if (!hasFiles(event)) return;
      dragDepth = Math.max(0, dragDepth - 1);
      if (dragDepth === 0) viewer.classList.remove('is-dragover');
    });
    workspace.addEventListener('drop', (event) => {
      if (!hasFiles(event)) return;
      event.preventDefault();
      dragDepth = 0;
      viewer.classList.remove('is-dragover');
      const files = event.dataTransfer.files;
      if (files && files.length) loadUserFile(files[0]);
    });
    window.addEventListener('dragover', (event) => {
      if (hasFiles(event)) event.preventDefault();
    });
    window.addEventListener('drop', (event) => {
      if (!hasFiles(event)) return;
      event.preventDefault();
      dragDepth = 0;
      viewer.classList.remove('is-dragover');
    });

    // Paste from clipboard
    window.addEventListener('paste', (event) => {
      const target = event.target;
      if (target && ['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName)) return;
      if (target && target.isContentEditable) return;
      const items = event.clipboardData && event.clipboardData.items;
      if (!items) return;
      for (const item of items) {
        if (item.kind === 'file' && item.type && item.type.startsWith('image/')) {
          const file = item.getAsFile();
          if (file) {
            event.preventDefault();
            loadUserFile(file);
          }
          break;
        }
      }
    });
  }

  function bindChrome() {
    const header = $('#siteHeader');
    const onScroll = () => {
      if (header) header.classList.toggle('is-scrolled', window.scrollY > 8);
    };
    window.addEventListener('scroll', onScroll, { passive: true });
    onScroll();

    $$('.code-tab').forEach((tab) => {
      tab.addEventListener('click', () => showCodeTab(tab.dataset.codeTab));
    });
    const copyBtn = $('#copyCodeBtn');
    if (copyBtn) copyBtn.addEventListener('click', copyCurrentCode);
  }

  // ---------------------------------------------------------------------
  // Boot
  // ---------------------------------------------------------------------

  async function init() {
    bindControls();
    bindViewer();
    setupSplit();
    bindChrome();

    try {
      const response = await fetch(`${API}/presets`, { headers: { Accept: 'application/json' } });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const data = await response.json();
      DEFAULTS = { ...FALLBACK_DEFAULTS, ...(data.defaults || {}) };
      limits = { ...FALLBACK_LIMITS, ...(data.limits || {}) };
      presets = Array.isArray(data.presets) ? data.presets : [];
    } catch (_) {
      DEFAULTS = { ...FALLBACK_DEFAULTS };
      presets = [];
      showToast('Сервер не отвечает. Запустите его и обновите страницу — без него симуляция недоступна.', 'error');
    }

    state = { ...DEFAULTS };
    renderPresets();
    syncUI();
    updateApiExamples();
  }

  init();
})();
