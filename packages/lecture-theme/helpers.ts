import type { LectureBridge } from '@sst/lecture-bridge';

function escHtml(s: string): string {
  return s
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');
}

function highlightPython(src: string): string {
  const tokenRe =
    /(#[^\n]*|"""[\s\S]*?"""|'''[\s\S]*?'''|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\b(?:import|from|as|def|return|if|elif|else|for|while|in|not|and|or|is|None|True|False|continue|break|raise|class|with|try|except)\b|\b(?:len|range|float|int|str|list|dict|set|tuple|min|max|sum|print|round|enumerate|zip|sorted)\b|\b\d+(?:\.\d+)?\b|(?<=def\s)[a-zA-Z_]\w*)/g;
  let out = '';
  let last = 0;
  for (const m of src.matchAll(tokenRe)) {
    const idx = m.index ?? 0;
    if (idx > last) {
      out += escHtml(src.slice(last, idx));
    }
    const tok = m[0];
    let cls = '';
    if (tok.startsWith('#')) cls = 'tok-com';
    else if (tok.startsWith('"') || tok.startsWith("'")) cls = 'tok-str';
    else if (/^\d/.test(tok)) cls = 'tok-num';
    else if (
      /^(import|from|as|def|return|if|elif|else|for|while|in|not|and|or|is|None|True|False|continue|break|raise|class|with|try|except)$/.test(
        tok
      )
    ) {
      cls = 'tok-kw';
    } else if (
      /^(len|range|float|int|str|list|dict|set|tuple|min|max|sum|print|round|enumerate|zip|sorted)$/.test(
        tok
      )
    ) {
      cls = 'tok-bi';
    } else {
      cls = 'tok-fn';
    }
    out += `<span class="${cls}">${escHtml(tok)}</span>`;
    last = idx + tok.length;
  }
  if (last < src.length) {
    out += escHtml(src.slice(last));
  }
  return out;
}

export function initCodeCards(): void {
  document.querySelectorAll<HTMLElement>('main pre').forEach((pre) => {
    const code = pre.querySelector('code');
    if (!code || pre.parentElement?.classList.contains('code-card')) return;
    const raw = code.textContent || '';
    code.innerHTML = highlightPython(raw);

    const card = document.createElement('div');
    card.className = 'code-card';
    card.setAttribute('data-sst-no-annotate', '');

    const head = document.createElement('div');
    head.className = 'code-head';
    const lang = document.createElement('span');
    lang.textContent = 'python';
    const copyBtn = document.createElement('button');
    copyBtn.type = 'button';
    copyBtn.className = 'code-copy';
    copyBtn.textContent = 'Copy';
    copyBtn.addEventListener('click', () => {
      if (navigator.clipboard?.writeText) {
        navigator.clipboard.writeText(raw).catch(() => {});
      }
      copyBtn.textContent = 'Copied';
      window.setTimeout(() => {
        copyBtn.textContent = 'Copy';
      }, 1500);
    });

    head.appendChild(lang);
    head.appendChild(copyBtn);
    pre.parentNode?.insertBefore(card, pre);
    card.appendChild(head);
    card.appendChild(pre);
  });
}

export function initCheckpoints(bridge?: LectureBridge): void {
  document.querySelectorAll<HTMLElement>('.checkpoint').forEach((box, idx) => {
    const opts = Array.from(box.querySelectorAll<HTMLButtonElement>('.checkpoint-opt'));
    const fb = box.querySelector<HTMLElement>('.checkpoint-fb');
    if (!opts.length || !fb) return;

    opts.forEach((btn) => {
      btn.addEventListener('click', () => {
        opts.forEach((b) => b.classList.remove('is-correct', 'is-wrong'));
        const isCorrect = btn.dataset.correct === 'true';
        btn.classList.add(isCorrect ? 'is-correct' : 'is-wrong');
        fb.textContent = btn.dataset.feedback || '';
        fb.classList.remove('is-correct', 'is-wrong');
        fb.classList.add('show', isCorrect ? 'is-correct' : 'is-wrong');
        bridge?.emitInteraction(box.id || `checkpoint-${idx + 1}`, 'answer', {
          correct: isCorrect,
        });
      });
    });
  });
}
