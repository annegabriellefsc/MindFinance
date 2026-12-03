
const app = document.querySelector('#app');
const toastEl = document.querySelector('#toast');
const state = {
  user: null,
  data: null,
  page: 'overview',
  txFilter: 'all',
  periodMode: 'month',
  periodMonth: `${new Date().getFullYear()}-${String(new Date().getMonth()+1).padStart(2,'0')}`,
  periodYear: String(new Date().getFullYear()),
  periodStart: '',
  periodEnd: '',
  assistantOpen: false,
  assistantUseAccount: false,
  assistantMessages: []
};

const accents = {
  violet: '#9873f8',
  blue: '#67a9ff',
  green: '#5bc9a0',
  rose: '#ee83a5',
  amber: '#e9b460'
};

const categories = {
  Moradia: ['⌂', '#9a77ef'],
  Mercado: ['▧', '#5dc8a0'],
  Transporte: ['↗', '#68adf5'],
  Assinaturas: ['◌', '#edae58'],
  Lazer: ['✦', '#ed829e'],
  Saúde: ['＋', '#74b9bf'],
  Educação: ['▤', '#aa89f6'],
  Outros: ['•', '#91909a'],
  Salário: ['↓', '#5dc8a0'],
  Extra: ['✧', '#68adf5'],
  Metas: ['◎', '#e9b460']
};

const money = (value) => Number(value || 0).toLocaleString('pt-BR', {
  style: 'currency',
  currency: 'BRL'
});

function parseMoneyInput(value) {
  let normalized = String(value ?? '').trim().replace(/R\$|\s/g, '');
  if (!normalized) return 0;
  if (normalized.includes(',')) {
    normalized = normalized.replace(/\./g, '').replace(',', '.');
  } else if (/^\d{1,3}(\.\d{3})+$/.test(normalized)) {
    normalized = normalized.replace(/\./g, '');
  }
  return Number(normalized);
}

function formatMoneyInput(value) {
  const amount = parseMoneyInput(value);
  return Number.isFinite(amount)
    ? amount.toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
    : String(value ?? '');
}

function formatMoneyTyping(value, caret = String(value ?? '').length) {
  const raw = String(value ?? '').replace(/R\$|\s/g, '');
  const prefix = raw.slice(0, caret);
  const commaIndex = raw.lastIndexOf(',');
  const lastDot = raw.lastIndexOf('.');
  const dotCount = (raw.match(/\./g) || []).length;
  const dotDecimal = commaIndex < 0 && dotCount === 1 && raw.length - lastDot - 1 <= 2;
  const decimalMark = commaIndex >= 0 ? ',' : dotDecimal ? '.' : '';
  const decimalIndex = decimalMark ? raw.lastIndexOf(decimalMark) : -1;
  const integerSource = decimalIndex >= 0 ? raw.slice(0, decimalIndex) : raw;
  const fractionSource = decimalIndex >= 0 ? raw.slice(decimalIndex + 1) : '';
  const integerDigits = integerSource.replace(/\D/g, '');
  const fractionDigits = fractionSource.replace(/\D/g, '').slice(0, 2);
  const groupedInteger = integerDigits.replace(/\B(?=(\d{3})+(?!\d))/g, '.');
  const formatted = groupedInteger + (decimalMark ? `,${fractionDigits}` : '');
  const prefixDecimalIndex = decimalMark ? prefix.lastIndexOf(decimalMark) : -1;
  let nextCaret;
  if (prefixDecimalIndex >= 0 && formatted.includes(',')) {
    const decimalsBefore = prefix.slice(prefixDecimalIndex + 1).replace(/\D/g, '').length;
    nextCaret = formatted.indexOf(',') + 1 + Math.min(decimalsBefore, fractionDigits.length);
  } else {
    const digitsBefore = prefix.replace(/\D/g, '').length;
    if (!digitsBefore) nextCaret = 0;
    else {
      let seen = 0;
      nextCaret = formatted.length;
      for (let index = 0; index < formatted.length; index++) {
        if (/\d/.test(formatted[index]) && ++seen === digitsBefore) {
          nextCaret = index + 1;
          break;
        }
      }
    }
  }
  return { value: formatted, caret: nextCaret };
}

function bindMoneyInputs(root) {
  root.querySelectorAll('[data-money-input]').forEach(input => {
    if (input.value) input.value = formatMoneyInput(input.value);
    input.addEventListener('input', () => {
      input.setCustomValidity('');
      const formatted = formatMoneyTyping(input.value, input.selectionStart ?? input.value.length);
      input.value = formatted.value;
      input.setSelectionRange(formatted.caret, formatted.caret);
    });
    input.addEventListener('blur', () => {
      if (!input.value.trim()) return;
      const amount = parseMoneyInput(input.value);
      if (!Number.isFinite(amount) || amount < 0) {
        input.setCustomValidity('Digite um valor em reais válido.');
        input.reportValidity();
        return;
      }
      input.setCustomValidity('');
      input.value = formatMoneyInput(amount);
    });
  });
}

function normalizeMoneyFields(payload, fields) {
  fields.forEach(field => {
    const amount = parseMoneyInput(payload[field]);
    payload[field] = Number.isFinite(amount) ? amount : 0;
  });
  return payload;
}

const esc = (value) => String(value ?? '').replace(/[&<>"']/g, (character) => ({
  '&': '&amp;',
  '<': '&lt;',
  '>': '&gt;',
  '"': '&quot;',
  "'": '&#39;'
}[character]));

const localDate = (date) => {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, '0');
  const day = String(date.getDate()).padStart(2, '0');
  return `${year}-${month}-${day}`;
};

const datePt = (date) => date
  ? new Date(`${date}T12:00:00`).toLocaleDateString('pt-BR', {
    day: '2-digit',
    month: 'short'
  })
  : '—';

const clickLock = { pending: 0, until: 0, button: null, timer: null };
function isClickLocked() {
  return clickLock.pending > 0 || Date.now() < clickLock.until;
}
function showLoading(on) {
  document.body.classList.toggle('is-busy', on);
  clickLock.button?.classList.toggle('is-loading', on);
  if (!on) clickLock.button = null;
}
function unlockClicks() {
  clickLock.until = 0;
  clearTimeout(clickLock.timer);
  showLoading(false);
}
const NAVIGATION_BUTTONS = '[data-page], #sidebar-toggle, .assistant-toggle, .assistant-close, .modal-close, .cancel-modal, [data-cancel-draft]';
['click', 'submit'].forEach(type => document.addEventListener(type, event => {
  if (type === 'click' && !event.target.closest('button')) return;
  if (type === 'click' && event.target.closest(NAVIGATION_BUTTONS)) return;
  if (isClickLocked()) {
    event.preventDefault();
    event.stopImmediatePropagation();
    return;
  }
  clickLock.button = type === 'submit'
    ? event.submitter || event.target.querySelector('button:not([type="button"])')
    : event.target.closest('button');
}, true));

async function api(path, options = {}) {
  if (location.protocol === 'file:') {
    throw new Error('O login precisa do servidor. Abra o arquivo iniciar.bat e acesse http://127.0.0.1:8000.');
  }
  const writes = Boolean(options.method) && options.method !== 'GET';
  if (writes) {
    clickLock.pending += 1;
    showLoading(true);
  }

  let response;
  try {
    response = await fetch(path, {
      headers: { 'Content-Type': 'application/json' },
      ...options
    });
  } catch {
    if (writes) {
      clickLock.pending -= 1;
      unlockClicks();
    }
    throw new Error('Não foi possível conectar ao servidor. Inicie o MindFinance pelo arquivo iniciar.bat e abra http://127.0.0.1:8000.');
  }

  const body = await response.json().catch(() => ({}));
  if (writes) {
    clickLock.pending -= 1;
    clickLock.until = response.ok ? Date.now() + 1500 : 0;
    if (response.ok) clickLock.timer = setTimeout(unlockClicks, 1500);
    else unlockClicks();
  }
  if (!response.ok) {
    const message = body.error || (response.status === 404
      ? 'Abra o MindFinance em http://127.0.0.1:8000 usando iniciar.bat.'
      : 'Não foi possível concluir.');
    const error = new Error(message);
    error.data = body;
    throw error;
  }
  return body;
}

function notify(message) {
  const openDialog = document.querySelector('dialog[open]');
  (openDialog || document.body).append(toastEl);
  toastEl.textContent = message;
  toastEl.classList.add('show');
  clearTimeout(notify.timer);
  notify.timer = setTimeout(() => toastEl.classList.remove('show'), 2600);
}

function applyPrefs(user) {
  document.documentElement.dataset.theme = user?.theme || 'dark';
  document.documentElement.dataset.accent = user?.accent || 'violet';
}

const publicThemeStorageKey = 'mindfinance-public-theme';

function getPublicTheme() {
  try {
    const saved = localStorage.getItem(publicThemeStorageKey);
    if (saved === 'light' || saved === 'dark') return saved;
  } catch {}
  return document.documentElement.dataset.theme === 'light' ? 'light' : 'dark';
}

function setPublicTheme(theme) {
  const selected = theme === 'light' ? 'light' : 'dark';
  document.documentElement.dataset.theme = selected;
  try {
    localStorage.setItem(publicThemeStorageKey, selected);
  } catch {}
  document.querySelectorAll('[data-public-theme]').forEach((button) => {
    const active = button.dataset.publicTheme === selected;
    button.classList.toggle('active', active);
    button.setAttribute('aria-pressed', String(active));
  });
}

function publicThemeControl() {
  const theme = getPublicTheme();
  return `<div class="public-theme-toggle" role="group" aria-label="Tema do site">
    <button type="button" class="public-theme-choice ${theme === 'dark' ? 'active' : ''}" data-public-theme="dark" aria-label="Tema escuro" aria-pressed="${theme === 'dark'}" title="Tema escuro">☾</button>
    <button type="button" class="public-theme-choice ${theme === 'light' ? 'active' : ''}" data-public-theme="light" aria-label="Tema claro" aria-pressed="${theme === 'light'}" title="Tema claro">☼</button>
  </div>`;
}

function brand() {
  return `<a class="brand" href="/" aria-label="Ir para a página inicial do MindFinance">
    <img class="brand-image" src="imagens/logo-transparente.png" alt="MindFinance">
  </a>`;
}

function bindBrandHome() {
  document.querySelectorAll('.brand').forEach((link) => {
    link.addEventListener('click', (event) => {
      event.preventDefault();
      if (state.user) {
        state.page = 'overview';
        render();
      } else {
        state.user = null;
        state.data = null;
        state.assistantMessages = [];
        state.assistantOpen = false;
        state.assistantUseAccount = false;
        history.replaceState(null, '', '/');
        authPage('welcome');
      }

      window.scrollTo({ top: 0, behavior: 'smooth' });
    });
  });
}

function landingPage() {
  return `
    <main class="landing-page">
      <div class="landing-scroll-progress" aria-hidden="true"><span></span></div>
      <header class="site-header landing-header">
        ${brand()}
        <nav class="landing-links" aria-label="Seções da página">
          <a href="#recursos">Recursos</a>
          <a href="#mindi">Mindi</a>
          <a href="#mercado">Mercado</a>
          <a href="#personalizar">Personalize</a>
        </nav>
        <div class="landing-actions">
          ${publicThemeControl()}
          <button class="button ghost" id="go-login" type="button">Entrar</button>
          <button class="button" id="go-register" type="button">Criar conta <span>→</span></button>
        </div>
      </header>

      <section class="landing-hero" id="inicio">
        <div class="hero-copy" data-reveal>
          <div class="eyebrow"><i></i> ORGANIZAÇÃO FINANCEIRA SEM COMPLICAÇÃO</div>
          <h1>Mais clareza para<br><span>cuidar do seu dinheiro.</span></h1>
          <p>Reúna sua renda, seus gastos e seus planos em um só lugar. Acompanhe o mês com simplicidade e decida seus próximos passos com mais confiança.</p>
          <div class="hero-actions">
            <button class="button" id="demo-login" type="button">Conhecer a demonstração <span>↗</span></button>
            <button class="button secondary" id="hero-create" type="button">Começar agora</button>
          </div>
          <div class="hero-caption"><span class="caption-check">✓</span> Uma visão simples, no seu ritmo</div>
        </div>

        <div class="preview-card landing-dashboard" data-reveal>
          <div class="preview-top">
            <div><span class="preview-overline">VISÃO GERAL · EXEMPLO</span><h2>Seu mês, em perspectiva</h2></div>
            <span class="preview-badge">● Setembro</span>
          </div>
          <div class="preview-balance">
            <span>Saldo disponível</span><strong>R$ 2.495,00</strong>
            <small>Você ainda está dentro do seu orçamento</small>
          </div>
          <div class="landing-budget-row"><span>Renda usada</span><strong>56%</strong></div>
          <div class="progress landing-budget-progress"><span style="width:56%"></span></div>
          <div class="landing-preview-list">
            <div><span class="landing-preview-icon housing">⌂</span><span>Moradia<small>Aluguel e contas fixas</small></span><strong>R$ 1.685</strong></div>
            <div><span class="landing-preview-icon market">▧</span><span>Mercado<small>Compras do mês</small></span><strong>R$ 700</strong></div>
          </div>
          <div class="landing-preview-foot"><span>◎ Viagem dos sonhos</span><strong>48% da meta</strong></div>
        </div>
      </section>

      <div class="landing-proof-row" data-reveal>
        <span>Planejamento mensal</span><i></i><span>Gastos por categoria</span><i></i><span>Metas no seu ritmo</span><i></i><span>Mercado na sua conta</span>
      </div>

      <section class="landing-section resource-section" id="recursos">
        <div class="section-heading" data-reveal>
          <span class="eyebrow"><i></i> SEU DINHEIRO, MAIS ORGANIZADO</span>
          <h2>O que você precisa,<br><span>sem complicar.</span></h2>
          <p>Do primeiro lançamento à próxima conquista, acompanhe tudo em um painel claro e fácil de entender.</p>
        </div>
        <div class="landing-feature-grid">
          <article class="landing-feature-card" data-reveal>
            <span class="landing-feature-icon">↗</span><span class="feature-kicker">01 · ACOMPANHE</span>
            <h3>Veja o mês por inteiro</h3>
            <p>Confira saldo, receitas e despesas e entenda como está seu orçamento.</p>
          </article>
          <article class="landing-feature-card" data-reveal>
            <span class="landing-feature-icon">▤</span><span class="feature-kicker">02 · REGISTRE</span>
            <h3>Organize os lançamentos</h3>
            <p>Inclua salário, contas fixas, gastos do dia a dia e qualquer renda extra.</p>
          </article>
          <article class="landing-feature-card" data-reveal>
            <span class="landing-feature-icon">◔</span><span class="feature-kicker">03 · ENTENDA</span>
            <h3>Descubra para onde vai</h3>
            <p>Explore gráficos por categoria e compare períodos para reconhecer seus hábitos.</p>
          </article>
          <article class="landing-feature-card" data-reveal>
            <span class="landing-feature-icon">◎</span><span class="feature-kicker">04 · PLANEJE</span>
            <h3>Cuide das suas metas</h3>
            <p>Acompanhe quanto falta para cada plano e receba um sinal quando o ritmo mudar.</p>
          </article>
        </div>
      </section>

      <section class="landing-section mindi-section" id="mindi">
        <div class="mindi-copy" data-reveal>
          <span class="eyebrow"><i></i> UMA AJUDINHA NA HORA CERTA</span>
          <h2>Conheça a <span>Mindi.</span></h2>
          <p>Uma assistente para conversar sobre suas finanças e aprender a usar o MindFinance, sem precisar procurar cada botão.</p>
          <ul class="mindi-benefits">
            <li><span>✓</span> Resume seus gastos e metas quando você entra na conta.</li>
            <li><span>✓</span> Explica onde registrar, editar e acompanhar informações.</li>
            <li><span>✓</span> Responde dúvidas gerais mesmo antes do login.</li>
          </ul>
          <button class="text-button landing-text-link" id="mindi-demo" type="button">Conhecer a demonstração <span>→</span></button>
        </div>
        <div class="mindi-preview" data-reveal>
          <div class="mindi-preview-head"><span class="mindi-face" aria-hidden="true"><i></i><i></i><b></b></span><span><strong>Mindi</strong><small>Sua assistente financeira</small></span><span class="mindi-status">● disponível</span></div>
          <div class="mindi-chat">
            <div class="mindi-chat-user">Como está meu mês?</div>
            <div class="mindi-chat-answer"><strong>Oi! ✦</strong><p>Você usou 56% da renda neste exemplo. Moradia é sua maior categoria até agora.</p><small>Exemplo com dados demonstrativos</small></div>
            <div class="mindi-chat-user">Onde altero uma meta?</div>
            <div class="mindi-chat-answer compact"><p>Abra Metas no menu e escolha Editar no cartão do seu objetivo.</p></div>
          </div>
          <div class="mindi-chat-input"><span>Pergunte algo para a Mindi…</span><b>↑</b></div>
        </div>
      </section>

      <section class="landing-section mindi-section market-section" id="mercado">
        <div class="mindi-copy" data-reveal>
          <span class="eyebrow"><i></i> NOVIDADE PARA QUEM TEM CONTA</span>
          <h2>Acompanhe o <span>mercado.</span></h2>
          <p>Ao criar sua conta, você tem acesso à aba Mercado: cotações, juros, inflação e notícias de economia, atualizadas enquanto você usa o site.</p>
          <ul class="mindi-benefits">
            <li><span>✓</span> Dólar, euro e bitcoin em tempo real.</li>
            <li><span>✓</span> Selic, CDI e inflação direto do Banco Central.</li>
            <li><span>✓</span> Quanto rendem R$ 1.000 no CDI e na poupança, e as últimas notícias.</li>
          </ul>
          <button class="text-button landing-text-link" id="market-create" type="button">Criar minha conta <span>→</span></button>
        </div>
        <div class="mindi-preview market-preview" data-reveal>
          <div class="mindi-preview-head"><span class="stat-glyph">↗</span><span><strong>Mercado</strong><small>Disponível na sua conta</small></span></div>
          <div class="market-preview-list">
            <div class="market-row"><span>Dólar</span><strong>R$ 5,60 <em class="positive">▲ 0,30%</em></strong></div>
            <div class="market-row"><span>Euro</span><strong>R$ 6,05 <em class="negative">▼ 0,10%</em></strong></div>
            <div class="market-row"><span>Selic</span><strong>13,75% ao ano</strong></div>
            <div class="market-row"><span>Últimas notícias</span><strong>g1 e InfoMoney</strong></div>
            <small class="market-example">Exemplo com valores ilustrativos</small>
          </div>
        </div>
      </section>

      <section class="landing-section personalize-section" id="personalizar">
        <div class="personalize-copy" data-reveal>
          <span class="eyebrow"><i></i> DO SEU JEITO</span>
          <h2>Um espaço com<br><span>a sua cara.</span></h2>
          <p>No Perfil, escolha entre o tema claro e o escuro e mude a cor predominante do painel quando quiser.</p>
          <div class="landing-palette" aria-label="Cores disponíveis no perfil">
            <span style="--palette-color:#9873f8" title="Roxo"></span>
            <span style="--palette-color:#498de7" title="Azul"></span>
            <span style="--palette-color:#2fae7d" title="Verde"></span>
            <span style="--palette-color:#d95483" title="Rosa"></span>
            <span style="--palette-color:#ca8d34" title="Âmbar"></span>
            <small>5 cores para escolher</small>
          </div>
          <div class="landing-theme-labels"><span>☾ Escuro</span><span>☼ Claro</span></div>
        </div>
        <div class="theme-showcase" data-reveal aria-label="Prévia dos temas e cores">
          <div class="theme-sample dark">
            <div class="theme-sample-top"><span>● ● ●</span><b>Visão geral</b><i></i></div>
            <div class="theme-sample-title">Seu saldo</div><strong>R$ 2.495,00</strong>
            <div class="theme-sample-bars"><i></i><i></i><i></i><i></i><i></i></div>
            <div class="theme-sample-line"><span></span><span></span><span></span></div>
          </div>
          <div class="theme-sample light">
            <div class="theme-sample-top"><span>● ● ●</span><b>Metas</b><i></i></div>
            <div class="theme-sample-title">Viagem dos sonhos</div><strong>48% concluído</strong>
            <div class="theme-sample-progress"><span></span></div>
            <div class="theme-sample-line"><span></span><span></span></div>
          </div>
          <span class="theme-showcase-note">Personalize em Perfil&nbsp; →</span>
        </div>
      </section>

      <section class="landing-section steps-section" id="como-funciona">
        <div class="section-heading centered" data-reveal>
          <span class="eyebrow"><i></i> PARA COMEÇAR</span>
          <h2>Três passos. Mais tranquilidade.</h2>
        </div>
        <div class="landing-steps">
          <article data-reveal><span>1</span><h3>Crie sua conta</h3><p>Ou entre na demonstração para conhecer o painel.</p></article>
          <article data-reveal><span>2</span><h3>Registre sua rotina</h3><p>Adicione renda, despesas fixas e gastos do dia a dia.</p></article>
          <article data-reveal><span>3</span><h3>Acompanhe seus planos</h3><p>Entenda seus hábitos e veja suas metas avançarem.</p></article>
        </div>
      </section>

      <section class="landing-final-cta" data-reveal>
        <div><span class="eyebrow"><i></i> UM PASSO DE CADA VEZ</span><h2>Vamos deixar seu dinheiro<br>mais fácil de entender?</h2><p>Explore o MindFinance com dados de exemplo ou comece seu próprio planejamento.</p></div>
        <div class="landing-final-actions"><button class="button" id="demo-footer" type="button">Conhecer demonstração <span>↗</span></button><button class="button secondary" id="footer-create" type="button">Criar minha conta</button></div>
      </section>

      <footer class="landing-foot">
        <span>MindFinance</span><span>Mais clareza para cuidar do que é seu.</span>
        <a href="#inicio">Voltar ao topo ↑</a>
      </footer>
    </main>
  `;
}

function setupLandingInteractions() {
  const page = document.querySelector('.landing-page');
  if (!page) return;

  const revealItems = page.querySelectorAll('[data-reveal]');
  const progress = page.querySelector('.landing-scroll-progress span');
  const header = page.querySelector('.landing-header');
  const links = page.querySelectorAll('.landing-links a[href^="#"]');
  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  if (!reduceMotion) {
    page.classList.add('has-scroll-motion');
  }

  function updatePage() {
    const pageHeight = document.documentElement.scrollHeight - window.innerHeight;
    const scrollPercent = pageHeight > 0 ? window.scrollY / pageHeight : 0;

    if (progress) {
      progress.style.transform = `scaleX(${scrollPercent})`;
    }

    if (header) {
      header.classList.toggle('is-scrolled', window.scrollY > 12);
    }

    revealItems.forEach((item) => {
      const itemPosition = item.getBoundingClientRect().top;
      if (reduceMotion || itemPosition < window.innerHeight - 30) {
        item.classList.add('is-visible');
      }
    });

    let currentLink = null;
    links.forEach((link) => {
      const section = page.querySelector(link.getAttribute('href'));
      if (section && section.getBoundingClientRect().top < window.innerHeight * 0.4) {
        currentLink = link;
      }
    });

    links.forEach((link) => {
      link.classList.toggle('is-current', link === currentLink);
    });
  }

  window.onscroll = updatePage;
  window.onresize = updatePage;
  updatePage();
}

function authPage(mode = 'welcome') {
  unlockClicks();
  if (state.assistantUseAccount) {
    state.assistantMessages = [];
    state.assistantOpen = false;
  }

  state.assistantUseAccount = false;
  if (!state.user) {
    setPublicTheme(getPublicTheme());
  }

  const isRegister = mode === 'register';

  if (mode === 'welcome') {
    app.innerHTML = landingPage();
    setupLandingInteractions();
  } else {
    const sideTitle = isRegister
      ? 'Seu próximo plano<br><span>começa aqui.</span>'
      : 'Boas escolhas,<br><span>começam com clareza.</span>';
    const cardLabel = isRegister ? 'UM BOM COMEÇO' : 'BEM-VINDA DE VOLTA';
    const cardTitle = isRegister ? 'Crie sua conta' : 'Entre na sua conta';
    const cardDescription = isRegister
      ? 'Leva só um minuto para organizar seu espaço.'
      : 'Acesse seu planejamento financeiro.';
    const nameField = isRegister ? `
      <div class="field">
        <label for="name">Nome</label>
        <input id="name" name="name" placeholder="Como podemos te chamar?" autocomplete="name" required>
      </div>` : '';
    const salaryField = isRegister ? `
      <div class="field">
        <label for="salary">Salário fixo mensal <span class="optional">opcional</span></label>
        <div class="input-prefix">
          <span>R$</span>
          <input id="salary" name="salary" type="text" inputmode="decimal" data-money-input placeholder="0,00" autocomplete="off">
        </div>
      </div>` : '';
    const passwordPlaceholder = isRegister
      ? 'Pelo menos 6 caracteres'
      : 'Digite sua senha';
    const passwordAutocomplete = isRegister ? 'new-password' : 'current-password';
    const submitLabel = isRegister ? 'Criar minha conta' : 'Entrar';
    const switchLabel = isRegister ? 'Entrar' : 'Criar conta';
    const switchQuestion = isRegister ? 'Já tem uma conta?' : 'Primeira vez por aqui?';

    app.innerHTML = `
      <main class="auth-page">
        <header class="site-header auth-header">
          ${brand()}
          <div class="auth-header-actions">
            ${publicThemeControl()}
            <button class="button ghost" id="go-back">← Início</button>
          </div>
        </header>

        <section class="auth-stage">
          <div class="auth-side-copy">
            <div class="eyebrow"><i></i> ORGANIZE DO SEU JEITO</div>
            <h1>${sideTitle}</h1>
            <p>Uma visão simples e organizada para você cuidar do seu dinheiro com mais confiança.</p>
            <div class="auth-benefit"><span>✓</span> Seus dados financeiros em um só lugar</div>
            <div class="auth-benefit"><span>✓</span> Metas e gastos fáceis de acompanhar</div>
          </div>

          <section class="auth-card">
            <span class="auth-kicker">${cardLabel}</span>
            <h2>${cardTitle}</h2>
            <p>${cardDescription}</p>

            <form id="auth-form" novalidate>
              ${nameField}
              <div class="field">
                <label for="email">E-mail</label>
                <input id="email" type="email" name="email" placeholder="voce@email.com" autocomplete="email" required>
              </div>
              ${salaryField}
              <div class="field">
                <label for="password">Senha</label>
                <input id="password" type="password" name="password" placeholder="${passwordPlaceholder}" autocomplete="${passwordAutocomplete}" required>
                ${isRegister ? '' : '<button class="text-button forgot-link" id="forgot-password" type="button">Esqueci minha senha</button>'}
              </div>
              ${isRegister ? `
              <div class="field">
                <label for="password-confirm">Confirme a senha</label>
                <input id="password-confirm" type="password" placeholder="Digite a senha de novo" autocomplete="new-password" required>
              </div>` : ''}
              <div class="auth-error" id="auth-error"></div>
              <button class="button full" type="submit">${submitLabel} <span>→</span></button>
            </form>

            <p class="auth-swap">
              ${switchQuestion}
              <button class="text-button" id="auth-switch">${switchLabel}</button>
            </p>
            <div class="auth-divider"><span>OU</span></div>
            <button class="button demo-button full" id="demo-login">Explorar demonstração <span>↗</span></button>
            <p class="demo-hint">Sem cadastro · com dados de exemplo</p>
          </section>
        </section>

        <footer class="landing-foot auth-foot">
          <span>MindFinance</span>
          <span>Mais clareza para cuidar do que é seu.</span>
          <span>Seus dados ficam neste dispositivo</span>
        </footer>
      </main>`;
  }

  bindMoneyInputs(app);

  document.querySelectorAll('[data-public-theme]').forEach((button) => {
    button.addEventListener('click', () => {
      setPublicTheme(button.dataset.publicTheme);
    });
  });

  document.querySelector('#go-login')?.addEventListener('click', () => authPage('login'));
  document.querySelector('#go-register')?.addEventListener('click', () => authPage('register'));
  document.querySelector('#hero-create')?.addEventListener('click', () => authPage('register'));
  document.querySelector('#demo-footer')?.addEventListener('click', demoLogin);
  document.querySelector('#mindi-demo')?.addEventListener('click', demoLogin);
  document.querySelector('#market-create')?.addEventListener('click', () => authPage('register'));
  document.querySelector('#footer-create')?.addEventListener('click', () => authPage('register'));
  document.querySelector('#go-back')?.addEventListener('click', () => authPage('welcome'));
  document.querySelector('#auth-switch')?.addEventListener('click', () => {
    authPage(isRegister ? 'login' : 'register');
  });
  document.querySelector('#demo-login')?.addEventListener('click', demoLogin);
  document.querySelector('#forgot-password')?.addEventListener('click', () => {
    forgotPage(document.querySelector('#email')?.value || '');
  });

  const form = document.querySelector('#auth-form');
  form?.addEventListener('submit', async (event) => {
    event.preventDefault();

    const formData = new FormData(form);
    const errorMessage = document.querySelector('#auth-error');
    const submitButton = form.querySelector('[type="submit"]');
    const userData = Object.fromEntries(formData.entries());

    errorMessage.textContent = '';
    if (isRegister && userData.password !== document.querySelector('#password-confirm').value) {
      errorMessage.textContent = 'As senhas não são iguais. Digite a mesma senha nos dois campos.';
      return;
    }
    submitButton.disabled = true;

    if (isRegister) {
      userData.salary = parseMoneyInput(userData.salary);
    }

    try {
      const path = isRegister ? '/api/register' : '/api/login';
      const result = await api(path, {
        method: 'POST',
        body: JSON.stringify(userData)
      });
      if (result.verify) {
        codePage(result.email, userData.password, result.message);
        return;
      }
      await loadApp();
    } catch (error) {
      if (error.data?.verify) {
        codePage(error.data.email, userData.password, error.message);
        return;
      }
      errorMessage.textContent = error.message;
      submitButton.disabled = false;
    }
  });

  app.insertAdjacentHTML('beforeend', assistantWidget());
  bindAssistant();
  bindBrandHome();
}

function codePage(email, password, message) {
  unlockClicks();
  app.innerHTML = `
    <main class="auth-page">
      <header class="site-header auth-header">
        ${brand()}
        <div class="auth-header-actions">
          ${publicThemeControl()}
          <button class="button ghost" id="go-back" type="button">← Início</button>
        </div>
      </header>
      <section class="auth-stage">
        <div class="auth-side-copy">
          <div class="eyebrow"><i></i> FALTA POUCO</div>
          <h1>Confirme seu<br><span>e-mail.</span></h1>
          <p>Assim garantimos que o e-mail cadastrado é mesmo seu.</p>
          <div class="auth-benefit"><span>✓</span> Sua conta já está salva</div>
          <div class="auth-benefit"><span>✓</span> O código vale por 15 minutos</div>
        </div>
        <section class="auth-card">
          <span class="auth-kicker">CONFIRMAÇÃO DE E-MAIL</span>
          <h2>Digite o código</h2>
          <p id="code-info">${esc(message)}</p>
          <form id="code-form" novalidate>
            <div class="field">
              <label for="code">Código de 6 dígitos</label>
              <input id="code" name="code" inputmode="numeric" maxlength="6" placeholder="000000" autocomplete="one-time-code" required>
            </div>
            <div class="auth-error" id="auth-error"></div>
            <button class="button full" type="submit">Confirmar e entrar <span>→</span></button>
          </form>
          <p class="auth-swap">
            Não recebeu?
            <button class="text-button" id="resend-code" type="button">Reenviar código</button>
          </p>
        </section>
      </section>
    </main>`;

  document.querySelectorAll('[data-public-theme]').forEach((button) => {
    button.addEventListener('click', () => setPublicTheme(button.dataset.publicTheme));
  });
  document.querySelector('#go-back').addEventListener('click', () => authPage('welcome'));
  bindBrandHome();

  const form = document.querySelector('#code-form');
  const input = document.querySelector('#code');
  const errorMessage = document.querySelector('#auth-error');
  input.focus();
  input.addEventListener('input', () => {
    input.value = input.value.replace(/\D/g, '').slice(0, 6);
  });

  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    const submit = form.querySelector('[type="submit"]');
    errorMessage.textContent = '';
    if (input.value.length !== 6) {
      errorMessage.textContent = 'O código tem 6 dígitos.';
      return;
    }
    submit.disabled = true;
    try {
      await api('/api/verify-email', {
        method: 'POST',
        body: JSON.stringify({ email, code: input.value })
      });
      notify('E-mail confirmado. Bem-vindo(a)!');
      await loadApp();
    } catch (error) {
      errorMessage.textContent = error.message;
      submit.disabled = false;
    }
  });

  document.querySelector('#resend-code').addEventListener('click', async () => {
    errorMessage.textContent = '';
    try {
      await api('/api/login', {
        method: 'POST',
        body: JSON.stringify({ email, password })
      });
      await loadApp();
    } catch (error) {
      if (error.data?.verify) document.querySelector('#code-info').textContent = error.message;
      else errorMessage.textContent = error.message;
    }
  });
}

function forgotPage(initialEmail = '') {
  unlockClicks();
  app.innerHTML = `
    <main class="auth-page">
      <header class="site-header auth-header">
        ${brand()}
        <div class="auth-header-actions">
          ${publicThemeControl()}
          <button class="button ghost" id="go-back" type="button">← Entrar</button>
        </div>
      </header>
      <section class="auth-stage">
        <div class="auth-side-copy">
          <div class="eyebrow"><i></i> ACONTECE COM TODO MUNDO</div>
          <h1>Vamos criar uma<br><span>senha nova.</span></h1>
          <p>Enviamos um código para o seu e-mail para confirmar que a conta é sua.</p>
          <div class="auth-benefit"><span>✓</span> Seus dados continuam salvos</div>
          <div class="auth-benefit"><span>✓</span> O código vale por 15 minutos</div>
        </div>
        <section class="auth-card">
          <span class="auth-kicker">RECUPERAR ACESSO</span>
          <h2>Esqueci minha senha</h2>
          <p id="forgot-info">Informe o e-mail da sua conta para receber um código.</p>
          <form id="forgot-email-form" novalidate>
            <div class="field">
              <label for="forgot-email">E-mail</label>
              <input id="forgot-email" type="email" placeholder="voce@email.com" autocomplete="email" value="${esc(initialEmail)}" required>
            </div>
            <button class="button full" type="submit">Enviar código <span>→</span></button>
          </form>
          <form id="forgot-reset-form" novalidate hidden>
            <div class="field">
              <label for="forgot-code">Código de 6 dígitos</label>
              <input id="forgot-code" inputmode="numeric" maxlength="6" placeholder="000000" autocomplete="one-time-code">
            </div>
            <div class="field">
              <label for="forgot-password-new">Nova senha</label>
              <input id="forgot-password-new" type="password" placeholder="Pelo menos 6 caracteres" autocomplete="new-password">
            </div>
            <div class="field">
              <label for="forgot-password-confirm">Confirme a nova senha</label>
              <input id="forgot-password-confirm" type="password" placeholder="Digite a nova senha de novo" autocomplete="new-password">
            </div>
            <button class="button full" type="submit">Salvar nova senha e entrar <span>→</span></button>
            <p class="auth-swap">Não recebeu? <button class="text-button" id="forgot-resend" type="button">Enviar outro código</button></p>
          </form>
          <div class="auth-error" id="auth-error"></div>
        </section>
      </section>
    </main>`;

  document.querySelectorAll('[data-public-theme]').forEach((button) => {
    button.addEventListener('click', () => setPublicTheme(button.dataset.publicTheme));
  });
  document.querySelector('#go-back').addEventListener('click', () => authPage('login'));
  bindBrandHome();

  const emailForm = document.querySelector('#forgot-email-form');
  const resetForm = document.querySelector('#forgot-reset-form');
  const emailInput = document.querySelector('#forgot-email');
  const codeInput = document.querySelector('#forgot-code');
  const passwordInput = document.querySelector('#forgot-password-new');
  const info = document.querySelector('#forgot-info');
  const errorMessage = document.querySelector('#auth-error');
  let email = '';
  emailInput.focus();
  codeInput.addEventListener('input', () => {
    codeInput.value = codeInput.value.replace(/\D/g, '').slice(0, 6);
  });

  async function requestCode() {
    errorMessage.textContent = '';
    email = emailInput.value.trim().toLowerCase();
    if (!email.includes('@')) {
      errorMessage.textContent = 'Informe um e-mail válido.';
      return;
    }
    try {
      const result = await api('/api/forgot-password', { method: 'POST', body: JSON.stringify({ email }) });
      info.textContent = result.message;
      emailForm.hidden = true;
      resetForm.hidden = false;
      codeInput.focus();
    } catch (error) {
      errorMessage.textContent = error.message;
    }
  }

  emailForm.addEventListener('submit', (event) => {
    event.preventDefault();
    requestCode();
  });
  document.querySelector('#forgot-resend').addEventListener('click', requestCode);

  resetForm.addEventListener('submit', async (event) => {
    event.preventDefault();
    errorMessage.textContent = '';
    if (codeInput.value.length !== 6) {
      errorMessage.textContent = 'O código tem 6 dígitos.';
      return;
    }
    if (passwordInput.value.length < 6) {
      errorMessage.textContent = 'A nova senha precisa ter pelo menos 6 caracteres.';
      return;
    }
    if (passwordInput.value !== document.querySelector('#forgot-password-confirm').value) {
      errorMessage.textContent = 'As senhas não são iguais. Digite a mesma senha nos dois campos.';
      return;
    }
    const submit = resetForm.querySelector('[type="submit"]');
    submit.disabled = true;
    try {
      await api('/api/reset-password', {
        method: 'POST',
        body: JSON.stringify({ email, code: codeInput.value, password: passwordInput.value })
      });
      notify('Senha alterada. Bem-vindo(a) de volta!');
      await loadApp();
    } catch (error) {
      errorMessage.textContent = error.message;
      submit.disabled = false;
    }
  });
}

async function demoLogin() {
  const button=document.querySelector('#demo-login');
  if(button)button.disabled=true;
  try {
    await api('/api/login', {
      method:'POST',body:JSON.stringify({
        email:'demo@mindfinance.app',password:'mindfinance'
      })
    });
    await loadApp()
  } catch(err) {
    const error=document.querySelector('#auth-error');
    if(error)error.textContent=err.message;
    else notify(err.message);
    if(button)button.disabled=false
  }
}
function nav() {
  const items = [
    ['overview', 'Visão geral', '<rect x="3.5" y="3.5" width="7" height="7" rx="1.5"/><rect x="13.5" y="3.5" width="7" height="7" rx="1.5"/><rect x="3.5" y="13.5" width="7" height="7" rx="1.5"/><rect x="13.5" y="13.5" width="7" height="7" rx="1.5"/>'],
    ['transactions', 'Lançamentos', '<path d="M7 3.5h8l4 4V20a1 1 0 0 1-1 1H7a2 2 0 0 1-2-2V5.5a2 2 0 0 1 2-2Z"/><path d="M14.5 3.5v5h5M8.5 13h7M8.5 16.5h7"/>'],
    ['planned', 'Despesas previstas', '<rect x="3.5" y="5" width="17" height="15.5" rx="2"/><path d="M3.5 10h17M8 3v4M16 3v4"/>'],
    ['spending', 'Meus gastos', '<path d="M4 19V5M4 19h17"/><path d="m7 15 4-4 3 2 6-7"/><path d="M17 6h3v3"/>'],
    ['goals', 'Metas', '<circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="4.5"/><circle cx="12" cy="12" r="1"/>'],
    ['market', 'Mercado', '<path d="M3.5 19.5h17"/><path d="m5 15 4.5-5 3.5 3 6-7"/><path d="M16 6h3v3"/>'],
    ['profile', 'Perfil', '<circle cx="12" cy="8" r="3.5"/><path d="M4.5 20a7.5 7.5 0 0 1 15 0"/>']
  ];

  return items.map(([id, label, icon]) => {
    const isActive = state.page === id;
    const currentPage = isActive ? 'page' : 'false';
    const activeClass = isActive ? 'active' : '';

    return `
      <button class="${activeClass}" data-page="${id}" type="button" aria-current="${currentPage}">
        <svg class="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor"
          stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          ${icon}
        </svg>
        <span class="nav-label">${label}</span>
      </button>`;
  }).join('');
}
function assistantWidget(isLoggedIn = Boolean(state.user)) {
  const isDemo = isLoggedIn && state.user.email === 'demo@mindfinance.app';
  const firstName = isDemo ? 'visitante' : (isLoggedIn ? state.user.name.split(' ')[0] : '');
  const welcomeMessage = isLoggedIn
    ? `Oi, ${esc(firstName)}! Eu sou a Mindi. Posso explicar como usar o site, conferir seus lançamentos, metas e contas a pagar, comparar com o mês passado e registrar ou excluir lançamentos para você. Experimente: “gastei 30 reais de uber”.`
    : 'Oi! Eu sou a Mindi. Posso explicar como usar o MindFinance e responder dúvidas gerais sobre orçamento, gastos e metas. Para analisar seus dados pessoais, entre na sua conta.';
  const suggestions = isLoggedIn
    ? [
      'Registra uma despesa de 50 reais no mercado',
      'Gastei mais que no mês passado?',
      'Quanto posso gastar por dia?',
      'O que tenho pra pagar?'
    ]
    : [
      'Como funciona o MindFinance?',
      'Como crio uma conta?',
      'Como vejo a divisão dos gastos?'
    ];
  const messages = state.assistantMessages.length
    ? state.assistantMessages.map(assistantMessageMarkup).join('')
    : `<article class="assistant-message from-assistant">
        <span>Mindi</span>
        <p>${welcomeMessage}</p>
      </article>`;
  const suggestionButtons = state.assistantMessages.length ? '' : `
    <div class="assistant-suggestions" aria-label="Sugestões de perguntas">
      ${suggestions.map((question) => `<button type="button" data-assistant-question="${esc(question)}">${esc(question)}</button>`).join('')}
    </div>`;
  const privacyNote = isLoggedIn
    ? 'Para responder sobre sua conta, a Mindi consulta seu cadastro no banco local do MindFinance. Não enviamos seus dados a serviços externos.'
    : 'Posso responder dúvidas gerais. Para consultar lançamentos, metas ou salário da sua conta, faça login.';
  const icon = `<svg class="assistant-icon" viewBox="0 0 24 24" fill="none" aria-hidden="true">
    <path d="M20 11.5a8 8 0 0 1-8 8H7l-3 1.5 1.3-4.2A8 8 0 1 1 20 11.5Z" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/>
    <circle cx="8.5" cy="12" r="1" fill="currentColor"/>
    <circle cx="12" cy="12" r="1" fill="currentColor"/>
    <circle cx="15.5" cy="12" r="1" fill="currentColor"/>
  </svg>`;

  return `<aside class="assistant-widget">
    <section class="assistant-panel" id="assistant-panel" role="dialog" aria-modal="false" aria-labelledby="assistant-title" ${state.assistantOpen ? '' : 'hidden'}>
      <header class="assistant-header">
        <span class="assistant-avatar">${icon}</span>
        <div><strong id="assistant-title">Mindi</strong><small>Sua assistente financeira</small></div>
        <button class="assistant-close" id="assistant-close" type="button" aria-label="Fechar Mindi">×</button>
      </header>
      <div class="assistant-messages" id="assistant-messages" aria-live="polite">${messages}</div>
      ${suggestionButtons}
      <form class="assistant-form" id="assistant-form">
        <label class="visually-hidden" for="assistant-input">Escreva sua pergunta</label>
        <input id="assistant-input" name="question" maxlength="240" placeholder="Pergunte como usar o site ou sobre suas finanças…" autocomplete="off">
        <button type="submit" aria-label="Enviar pergunta">↑</button>
      </form>
      <p class="assistant-footnote">${privacyNote}</p>
    </section>
    <button class="assistant-toggle" id="assistant-toggle" type="button" aria-controls="assistant-panel" aria-expanded="${state.assistantOpen}">
      <span class="assistant-toggle-icon">${icon}</span><span>Mindi</span>
    </button>
  </aside>`;
}

function assistantMessageMarkup({ role, text, draft, draftStatus }, index) {
  const buttons = draft && !draftStatus ? `
    <div class="assistant-confirm">
      <button type="button" class="button sm" data-confirm-draft="${index}">Confirmar</button>
      <button type="button" class="button ghost sm" data-cancel-draft="${index}">Cancelar</button>
    </div>` : '';
  return `
    <article class="assistant-message ${role === 'user' ? 'from-user' : 'from-assistant'}">
      <span>${role === 'user' ? 'Você' : 'Mindi'}</span>
      <p>${esc(text)}</p>
      ${buttons}
    </article>`;
}

function renderAssistantMessages() {
  unlockClicks();
  const container = document.querySelector('#assistant-messages');
  if (!container) return;
  container.innerHTML = state.assistantMessages.map(assistantMessageMarkup).join('');
  container.scrollTop = container.scrollHeight;
  bindDraftButtons();
}

function bindDraftButtons() {
  document.querySelectorAll('[data-confirm-draft]').forEach((button) => {
    button.addEventListener('click', () => answerDraft(Number(button.dataset.confirmDraft), true));
  });
  document.querySelectorAll('[data-cancel-draft]').forEach((button) => {
    button.addEventListener('click', () => answerDraft(Number(button.dataset.cancelDraft), false));
  });
}

async function answerDraft(index, confirmed) {
  const message = state.assistantMessages[index];
  if (!message?.draft || message.draftStatus) return;
  message.draftStatus = confirmed ? 'confirmado' : 'cancelado';

  if (!confirmed) {
    state.assistantMessages.push({ role: 'assistant', text: 'Tudo bem, não registrei nada.' });
    renderAssistantMessages();
    return;
  }

  try {
    if (message.draft.planned) {
      await api('/api/planned', { method: 'POST', body: JSON.stringify(message.draft.planned) });
      await refresh();
      state.assistantMessages.push({
        role: 'assistant',
        text: `Pronto! Cadastrei “${message.draft.planned.title}” nas Despesas previstas. Vou te lembrar por e-mail um dia antes e no dia do vencimento.`
      });
      renderAssistantMessages();
      notify('Despesa prevista salva.');
      return;
    }
    if (message.draft.delete_transaction) {
      await api(`/api/transactions/${message.draft.delete_transaction.id}/delete`, { method: 'POST', body: '{}' });
      await refresh();
      state.assistantMessages.push({
        role: 'assistant',
        text: `Pronto! Excluí “${message.draft.delete_transaction.title}” de ${money(message.draft.delete_transaction.amount)}.`
      });
      renderAssistantMessages();
      notify('Lançamento excluído.');
      return;
    }
    if (message.draft.cancel_planned) {
      await api(`/api/planned/${message.draft.cancel_planned.id}/delete`, { method: 'POST', body: '{}' });
      await refresh();
      state.assistantMessages.push({
        role: 'assistant',
        text: `Pronto! Encerrei a despesa fixa “${message.draft.cancel_planned.title}”. Os pagamentos já feitos continuam nos lançamentos.`
      });
      renderAssistantMessages();
      notify('Despesa fixa encerrada.');
      return;
    }
    if (message.draft.goal_id) {
      await depositGoal({ id: message.draft.goal_id }, message.draft.amount);
      state.assistantMessages.push({
        role: 'assistant',
        text: `Pronto! Guardei ${money(message.draft.amount)} na meta “${message.draft.goal_title}”. O valor já saiu do seu saldo.`
      });
      renderAssistantMessages();
      notify('Valor guardado na meta.');
      return;
    }
    await api('/api/transactions', {
      method: 'POST',
      body: JSON.stringify(message.draft)
    });
    const kind = message.draft.kind === 'expense' ? 'a despesa' : 'a receita';
    state.assistantMessages.push({
      role: 'assistant',
      text: `Pronto! Registrei ${kind} de ${money(message.draft.amount)} em ${message.draft.category}. Se quiser mudar algo, é só abrir Lançamentos e clicar em Editar.`
    });
    await refresh();
    renderAssistantMessages();
    notify('Lançamento salvo.');
  } catch (error) {
    message.draftStatus = null;
    state.assistantMessages.push({ role: 'assistant', text: error.message });
    renderAssistantMessages();
  }
}

async function sendAssistantQuestion(question) {
  const text = question.trim();
  if (!text) return;

  const pendingMessage = { role: 'assistant', text: 'A Mindi está preparando uma resposta…' };
  state.assistantMessages.push({ role: 'user', text }, pendingMessage);
  state.assistantMessages = state.assistantMessages.slice(-20);
  renderAssistantMessages();
  document.querySelectorAll('.assistant-suggestions').forEach((element) => element.remove());

  const form = document.querySelector('#assistant-form');
  const input = document.querySelector('#assistant-input');
  const submit = form.querySelector('[type="submit"]');
  input.disabled = true;
  submit.disabled = true;

  try {
    const result = await api('/api/assistant', {
      method: 'POST',
      body: JSON.stringify({
        question: text,
        requires_account: state.assistantUseAccount
      })
    });
    pendingMessage.text = result.answer;
    if (result.draft) pendingMessage.draft = result.draft;
  } catch (error) {
    pendingMessage.text = error.message || 'Não consegui consultar agora. Tente novamente.';
  }

  renderAssistantMessages();
  input.disabled = false;
  submit.disabled = false;
  input.focus();
}
function bindAssistant() {
  const panel = document.querySelector('#assistant-panel');
  const toggle = document.querySelector('#assistant-toggle');
  const input = document.querySelector('#assistant-input');
  const setOpen = (open) => {
    state.assistantOpen = open;
    panel.hidden = !open;
    toggle.setAttribute('aria-expanded', String(open));
    if (open) input.focus();
  };

  toggle.addEventListener('click', () => setOpen(!state.assistantOpen));
  document.querySelector('#assistant-close').addEventListener('click', () => setOpen(false));
  document.querySelector('#assistant-form').addEventListener('submit', (event) => {
    event.preventDefault();
    sendAssistantQuestion(input.value);
    input.value = '';
    input.focus();
  });
  document.querySelectorAll('[data-assistant-question]').forEach((button) => {
    button.addEventListener('click', () => sendAssistantQuestion(button.dataset.assistantQuestion));
  });
  bindDraftButtons();
}

function shell(content) {
  state.assistantUseAccount = true;
  window.onscroll = null;
  window.onresize = null;

  const isDemo = state.user.email === 'demo@mindfinance.app';
  const pageNames = {
    overview: 'Visão geral',
    transactions: 'Lançamentos',
    planned: 'Despesas previstas',
    market: 'Mercado',
    spending: 'Meus gastos',
    goals: 'Metas',
    profile: 'Perfil'
  };
  const userInitial = (state.user.name || 'M')[0].toUpperCase();
  const demoNotice = isDemo ? `
    <div class="demo-notice">
      <b>Você está na demonstração</b>
      <span>Estes dados de exemplo são separados do seu cadastro pessoal.</span>
    </div>` : '';

  app.innerHTML = `
    <aside class="app-sidebar" id="app-sidebar">
      <button class="sidebar-toggle" id="sidebar-toggle" type="button"
        aria-label="Expandir menu de navegação" aria-expanded="false">
        <span class="hamburger" aria-hidden="true"><i></i><i></i><i></i></span>
      </button>
      <nav class="main-nav" aria-label="Navegação principal">${nav()}</nav>
    </aside>

    <div class="web-shell logged-shell">
      <header class="site-header app-header">
        ${brand()}
        <div class="header-user">
          <button class="user-chip profile-shortcut" id="profile-shortcut" type="button"
            aria-label="Abrir perfil" title="Perfil">
            <span class="avatar">${esc(userInitial)}</span>
          </button>
        </div>
      </header>

      <main class="main">
        <div class="page-context">
          <span>MindFinance</span>
          <b>/</b>
          <strong>${pageNames[state.page]}</strong>
        </div>
        ${demoNotice}
        ${content}
      </main>

      <footer class="site-footer">
        <span>MindFinance</span>
        <span>Seu dinheiro, seus planos, no seu ritmo.</span>
      </footer>
    </div>`;

  app.insertAdjacentHTML('beforeend', assistantWidget());
  bindAssistant();
  bindBrandHome();

  const sidebar = document.querySelector('#app-sidebar');
  const toggle = document.querySelector('#sidebar-toggle');

  toggle.addEventListener('click', () => {
    const expanded = sidebar.classList.toggle('is-expanded');
    const label = expanded
      ? 'Recolher menu de navegação'
      : 'Expandir menu de navegação';

    toggle.setAttribute('aria-expanded', String(expanded));
    toggle.setAttribute('aria-label', label);

    if (!expanded) {
      toggle.blur();
    }
  });

  document.querySelector('.logged-shell').addEventListener('click', () => {
    if (window.innerWidth <= 680 && sidebar.classList.contains('is-expanded')) {
      sidebar.classList.remove('is-expanded');
      toggle.setAttribute('aria-expanded', 'false');
      toggle.setAttribute('aria-label', 'Expandir menu de navegação');
    }
  });

  document.querySelectorAll('[data-page]').forEach((button) => {
    button.addEventListener('click', () => {
      state.page = button.dataset.page;
      sidebar.classList.remove('is-expanded');
      toggle.setAttribute('aria-expanded', 'false');
      toggle.setAttribute('aria-label', 'Expandir menu de navegação');
      render();
    });
  });

  document.querySelector('#profile-shortcut').addEventListener('click', () => {
    state.page = 'profile';
    render();
  });
}
function stat(label,value,glyph,note,kind='') {
  return`<article class="card stat"><div class="stat-label"><span class="stat-glyph">${glyph}</span>${label}</div><div class="stat-value">${value}</div><div class="stat-note ${kind}">${note}</div></article>`
}
function expenses() {
  return currentMonthTransactions().filter(t=>t.kind==='expense')
}
function incomes() {
  return currentMonthTransactions().filter(t=>t.kind==='income')
}
function fixedSalaryThisMonth() {
  const hasSalaryEntry=incomes().some(t=>t.category==='Salário');
  return hasSalaryEntry?0:Number(state.user.salary||0)
}
function currentMonthTransactions() {
  const month=localDate(new Date()).slice(0,7);
  return state.data.transactions.filter(t=>t.happened_on.startsWith(month))
}
function currentWeekRange() {
  const today=new Date();
  const monday=new Date(today.getFullYear(),today.getMonth(),today.getDate());
  monday.setDate(monday.getDate()-((monday.getDay()+6)%7));
  const sunday=new Date(monday);
  sunday.setDate(monday.getDate()+6);
  return [localDate(monday),localDate(sunday)]
}
function selectedPeriodRange() {
  if(state.periodMode==='month'&&/^\d{4}-\d{2}$/.test(state.periodMonth)) {
    const [year,month]=state.periodMonth.split('-').map(Number);
    if(month<1||month>12)return null;
    return [`${state.periodMonth}-01`,localDate(new Date(year,month,0))]
  }
  if(state.periodMode==='year'&&/^\d{4}$/.test(state.periodYear))
    return [`${state.periodYear}-01-01`,`${state.periodYear}-12-31`];
  if(state.periodMode==='week')return currentWeekRange();
  if(state.periodMode==='custom'&&state.periodStart&&state.periodEnd&&state.periodStart<=state.periodEnd)
    return [state.periodStart,state.periodEnd];
  return null
}
function transactionsForSelectedPeriod() {
  const range=selectedPeriodRange();
  if(!range)return [];
  return state.data.transactions.filter(t=>t.happened_on>=range[0]&&t.happened_on<=range[1])
}
function selectedPeriodLabel() {
  const range=selectedPeriodRange();
  if(!range)return 'selecione as duas datas';
  if(state.periodMode==='month')return new Date(`${state.periodMonth}-15T12:00:00`).toLocaleDateString('pt-BR',{month:'long',year:'numeric'});
  if(state.periodMode==='year')return state.periodYear;
  if(state.periodMode==='week')return `semana atual · ${datePt(range[0])} a ${datePt(range[1])}`;
  return `${datePt(range[0])} a ${datePt(range[1])}`
}
function periodValidationMessage() {
  if(state.periodMode!=='custom')return '';
  if(!state.periodStart||!state.periodEnd)return 'Informe a data inicial e a data final para gerar a análise.';
  if(state.periodStart>state.periodEnd)return 'A data inicial deve ser anterior ou igual à data final.';
  return ''
}
function periodControls() {
  const range=selectedPeriodRange();
  let selector='';
  if(state.periodMode==='month')selector=`<label class="period-control" for="period-month"><span>Mês da análise</span><input id="period-month" type="month" value="${esc(state.periodMonth)}"></label>`;
  if(state.periodMode==='year')selector=`<label class="period-control" for="period-year"><span>Ano da análise</span><input id="period-year" type="number" min="1900" max="2100" step="1" value="${esc(state.periodYear)}"></label>`;
  if(state.periodMode==='week')selector=`<div class="period-week-info"><span>Semana atual</span><strong>${range?`${datePt(range[0])} a ${datePt(range[1])}`:'—'}</strong></div>`;
  if(state.periodMode==='custom')selector=`<label class="period-control" for="period-start"><span>Data inicial</span><input id="period-start" type="date" value="${esc(state.periodStart)}"></label><label class="period-control" for="period-end"><span>Data final</span><input id="period-end" type="date" value="${esc(state.periodEnd)}"></label>`;
  return `<div class="period-toolbar"><label class="period-control" for="period-mode"><span>Período</span><select id="period-mode"><option value="month" ${state.periodMode==='month'?'selected':''}>Mensal</option><option value="year" ${state.periodMode==='year'?'selected':''}>Anual</option><option value="week" ${state.periodMode==='week'?'selected':''}>Semanal</option><option value="custom" ${state.periodMode==='custom'?'selected':''}>Personalizado</option></select></label>${selector}</div>`
}
function total(list) {
  return list.reduce((sum,t)=>sum+Number(t.amount),0)
}
function categoriesTotals() {
  return expenses().reduce((out,t)=> {
    out[t.category]=(out[t.category]||0)+Number(t.amount);
    return out
  },{})
}
function txRows(items,editable=false) {
  if(!items.length)return`<tr><td class="table-empty" colspan="${editable?5:4}">Ainda não há lançamentos neste período.</td></tr>`;
  return items.map(t=> {
    const[icon,color]=categories[t.category]||categories.Outros;
    return`<tr><td><span class="transaction-name"><span class="category-badge" style="color:${color}">${icon}</span>${esc(t.title)}</span></td><td class="muted">${esc(t.category)}</td><td class="muted">${datePt(t.happened_on)}${t.recurring?' · fixa':''}</td><td class="amount ${t.kind==='income'?'positive':''}">${t.kind==='income'?'+':'−'} ${money(t.amount)}</td>${editable?`<td class="table-action">${t.category==='Metas'?`<button class="button ghost sm" type="button" data-delete-entry="${t.id}">Excluir</button>`:`<button class="button ghost sm" type="button" data-edit-entry="${t.id}">Editar</button>`}</td>`:''}</tr>`
  }).join('')
}
function recentTable(items,editable=false) {
  return`<div class="table-wrap"><table><thead><tr><th>Descrição</th><th>Categoria</th><th>Data</th><th style="text-align:right">Valor</th>${editable?'<th class="table-action">Ações</th>':''}</tr></thead><tbody>${txRows(items,editable)}</tbody></table></div>`
}
function goalsView(limit=2) {
  const list=activeGoals().slice(0,limit);
  if(!list.length)return`<div class="table-empty">Crie sua primeira meta para acompanhar o progresso.</div>`;
  return list.map(g=> {
    const pct=Math.min(100,Math.round(Number(g.saved)/Number(g.target)*100));
    const remain=Math.max(0,Number(g.target)-Number(g.saved));
    return`<div class="goal-row"><span class="goal-icon">◎</span><div class="goal-info"><div class="goal-top"><strong>${esc(g.title)}</strong><span>${pct}%</span></div><div class="progress"><span style="width:${pct}%"></span></div><div class="goal-meta"><span>${money(g.saved)} guardados</span><span>faltam ${money(remain)}</span></div></div></div>`
  }).join('')
}
function insightMarkup(income,expense,cats) {
  let parts=[];
  if(income>0) {
    const pct=Math.round(expense/income*100);
    parts.push(`<div class="insight"><span class="insight-icon">${pct>85?'⚑':'✦'}</span><div><strong>${pct>85?'Atenção ao ritmo dos gastos':'Você está no controle'}</strong><p>Você usou ${pct}% da renda registrada neste mês. ${pct>85?'Revise os próximos gastos para manter espaço no orçamento.':'Continue assim e mantenha suas metas por perto.'}</p></div></div>`)
  }
  const top=Object.entries(cats).sort((a,b)=>b[1]-a[1])[0];
  if(top)parts.push(`<div class="insight"><span class="insight-icon">↗</span><div><strong>${esc(top[0])} é sua maior categoria</strong><p>${money(top[1])} neste mês · ${expense?Math.round(top[1]/expense*100):0}% das despesas registradas.</p></div></div>`);
  if(!parts.length)parts.push(`<div class="insight"><span class="insight-icon">✧</span><div><strong>Vamos começar juntos</strong><p>Registre uma renda ou despesa para receber um resumo do seu mês.</p></div></div>`);
  return parts.join('')
}
function overview() {
  const fixedSalary = fixedSalaryThisMonth();
  const income = total(incomes()) + fixedSalary;
  const expense = total(expenses());
  const balance = income - expense;
  const categories = categoriesTotals();
  const isDemo = state.user.email === 'demo@mindfinance.app';
  const userName = esc(state.user.name.split(' ')[0]);
  const monthName = new Date().toLocaleDateString('pt-BR', {
    month: 'long',
    year: 'numeric'
  });
  const title = isDemo ? 'Conheça o MindFinance por dentro' : `Olá, ${userName} 👋`;
  const description = isDemo
    ? 'Explore os recursos usando dados fictícios de exemplo.'
    : 'Um panorama claro do seu mês, um passo de cada vez.';
  const salaryNote = fixedSalary
    ? `Inclui salário fixo de ${money(fixedSalary)}`
    : 'Inclui salário e extras';

  return `
    <div class="heading-row">
      <div>
        <div class="eyebrow">Seu resumo financeiro</div>
        <h1>${title}</h1>
        <p>${description}</p>
      </div>
      <button class="button" id="add-entry">＋ Novo lançamento</button>
    </div>

    <section class="stats">
      ${stat('Saldo do mês', money(balance), '◒', 'Receitas menos despesas', balance >= 0 ? 'positive' : 'negative')}
      ${stat('Receitas do mês', money(income), '↙', salaryNote, 'positive')}
      ${stat('Despesas do mês', money(expense), '↗', `${expenses().length} ${expenses().length === 1 ? 'lançamento registrado' : 'lançamentos registrados'}`)}
      ${stat('Metas ativas', String(activeGoals().length), '◎', 'Seus planos em andamento')}
    </section>

    <section class="card flow-card">
      <div class="card-head">
        <div>
          <h2>Fluxo do mês</h2>
          <p>Receitas e despesas registradas em ${monthName}</p>
        </div>
        <div class="legend">
          <span><i class="dot"></i> Receitas</span>
          <span><i class="dot expense"></i> Despesas</span>
        </div>
      </div>
      <div class="chart-wrap">
        <canvas id="flow-chart" aria-label="Gráfico de receitas e despesas por dia"></canvas>
      </div>
    </section>

    <article class="card recent-card">
      <div class="card-head">
        <div>
          <h2>Últimos lançamentos</h2>
          <p>Movimentações mais recentes neste mês</p>
        </div>
        <div class="overview-actions">
          <button class="button ghost sm" id="all-spending">Ver divisão&nbsp; →</button>
          <button class="button ghost sm" id="all-transactions">Ver todos&nbsp; →</button>
        </div>
      </div>
      ${recentTable(currentMonthTransactions().slice(0, 5))}
    </article>

    <section class="bottom-grid">
      <article class="card">
        <div class="card-head">
          <div>
            <h2>Metas em andamento</h2>
            <p>Seu futuro também cabe no planejamento</p>
          </div>
          <button class="button ghost sm" id="all-goals">Ver metas&nbsp; →</button>
        </div>
        ${goalsView()}
      </article>
      <article class="card">
        <div class="card-head">
          <div>
            <h2>Um olhar sobre o mês</h2>
            <p>Informações com base nos seus lançamentos</p>
          </div>
        </div>
        ${insightMarkup(income, expense, categories)}
      </article>
    </section>`;
}
function spendingPage() {
  const filtered=transactionsForSelectedPeriod().filter(t=>t.kind==='expense');
  const grouped=filtered.reduce((result,item)=> {
    result[item.category] ||= [];
    result[item.category].push(item);
    return result;
  },{});
  const categoryTotals=Object.entries(grouped)
    .map(([name,items])=>({name,items,total:total(items)}))
    .sort((a,b)=>b.total-a.total);
  const expenseTotal=total(filtered);
  const top=categoryTotals[0];
  const stops=[];
  let angle=0;
  categoryTotals.forEach(({name,total:amount})=> {
    const color=(categories[name]||categories.Outros)[1];
    const next=angle+(expenseTotal?amount/expenseTotal*100:0);
    stops.push(`${color} ${angle}% ${next}%`);
    angle=next;
  });
  const categoriesMarkup=categoryTotals.length
    ? categoryTotals.map(({name,items,total:amount})=> {
      const [icon,color]=categories[name]||categories.Outros;
      const percent=expenseTotal?Math.round(amount/expenseTotal*100):0;
      const rows=items.sort((a,b)=>b.happened_on.localeCompare(a.happened_on)).map(item=>
        `<div class="spending-item"><span>${esc(item.title)}${item.recurring?' <small>Fixa</small>':''}</span><time>${datePt(item.happened_on)}</time><strong>${money(item.amount)}</strong></div>`
      ).join('');
      return `<article class="card spending-category"><div class="spending-category-head"><span class="spending-icon" style="--category-color:${color}">${icon}</span><div><h2>${esc(name)}</h2><p>${percent}% das despesas</p></div><strong>${money(amount)}</strong></div><div class="progress spending-progress"><span style="width:${percent}%;background:${color}"></span></div><div class="spending-items">${rows}</div></article>`;
    }).join('')
    : `<article class="card spending-empty"><span class="goal-icon">↗</span><h2>Nenhum gasto neste período</h2><p>Registre uma despesa para ver como seu dinheiro está sendo distribuído.</p><button class="button" id="add-spending-entry">＋ Adicionar despesa</button></article>`;
  const chartBackground=stops.length?`conic-gradient(${stops.join(',')})`:'var(--surface2)';
  const legend=categoryTotals.map(({name,total:amount})=> {
    const color=(categories[name]||categories.Outros)[1];
    return `<div class="spending-legend-row"><i style="--category-color:${color}"></i><span>${esc(name)}</span><strong>${money(amount)}</strong><b>${expenseTotal?Math.round(amount/expenseTotal*100):0}%</b></div>`;
  }).join('');
  const validation=periodValidationMessage();
  return `<div class="heading-row spending-heading"><div><div class="eyebrow">Visão por categoria</div><h1>Meus gastos</h1><p>Entenda para onde seu dinheiro está indo.</p></div></div>${periodControls()}${validation?`<div class="period-error" role="status">${esc(validation)}</div>`:''}<section class="spending-summary"><article class="card spending-chart-card"><div class="card-head"><div><h2>Divisão dos gastos</h2><p>${esc(selectedPeriodLabel())}</p></div></div><div class="spending-chart-content"><div class="spending-donut" role="img" aria-label="Gráfico de gastos totalizando ${money(expenseTotal)}" style="background:${chartBackground}"><div><span>Total</span><strong>${money(expenseTotal)}</strong></div></div><div class="spending-legend">${legend||'<p class="muted">Sem despesas neste período.</p>'}</div></div></article><article class="card spending-total-card"><span class="spending-total-label">Total no período</span><strong class="spending-total-value">${money(expenseTotal)}</strong><span>${filtered.length} ${filtered.length===1?'lançamento':'lançamentos'} · ${esc(selectedPeriodLabel())}</span>${top?`<div class="spending-top-category"><span>Maior categoria</span><strong>${esc(top.name)} · ${money(top.total)}</strong></div>`:''}</article></section><div class="spending-section-head"><div><h2>Gastos por categoria</h2><p>Detalhes dos lançamentos em ${esc(selectedPeriodLabel())}</p></div></div><section class="spending-category-grid">${categoriesMarkup}</section>`;
}
function drawFlow() {
  const canvas = document.querySelector('#flow-chart');
  if (!canvas) return;

  const canvasSize = canvas.getBoundingClientRect();
  const pixelRatio = window.devicePixelRatio || 1;
  canvas.width = canvasSize.width * pixelRatio;
  canvas.height = canvasSize.height * pixelRatio;

  const context = canvas.getContext('2d');
  context.scale(pixelRatio, pixelRatio);

  const chartWidth = canvasSize.width;
  const chartHeight = canvasSize.height;
  const padding = { left: 7, right: 7, top: 12, bottom: 26 };
  const innerWidth = chartWidth - padding.left - padding.right;
  const innerHeight = chartHeight - padding.top - padding.bottom;
  const numberOfPeriods = 5;
  const currentMonth = localDate(new Date()).slice(0, 7);

  function getWeekIndex(transaction) {
    const day = Number(transaction.happened_on.slice(8, 10));
    return Math.min(4, Math.floor((day - 1) / 7));
  }

  function groupByWeek(transactions) {
    return Array.from({ length: numberOfPeriods }, (_, index) => {
      const weekTransactions = transactions.filter((transaction) => {
        const isCurrentMonth = transaction.happened_on.startsWith(currentMonth);
        return isCurrentMonth && getWeekIndex(transaction) === index;
      });
      return total(weekTransactions);
    });
  }

  const incomeByWeek = groupByWeek(incomes());
  const expensesByWeek = groupByWeek(expenses());
  const highestValue = Math.max(100, ...incomeByWeek, ...expensesByWeek) * 1.18;
  const textColor = getComputedStyle(document.documentElement)
    .getPropertyValue('--muted');
  const borderColor = getComputedStyle(document.documentElement)
    .getPropertyValue('--border');

  context.font = '11px DM Sans, sans-serif';
  context.fillStyle = textColor;
  context.strokeStyle = borderColor;
  context.lineWidth = 1;

  for (let line = 0; line < 4; line++) {
    const y = padding.top + innerHeight * line / 3;
    context.beginPath();
    context.moveTo(padding.left, y);
    context.lineTo(chartWidth - padding.right, y);
    context.stroke();
  }

  const xPositions = Array.from({ length: numberOfPeriods }, (_, index) => {
    return padding.left + innerWidth * index / (numberOfPeriods - 1);
  });
  const series = [
    { values: incomeByWeek, color: '#62c69d' },
    { values: expensesByWeek, color: '#ee8292' }
  ];

  series.forEach(({ values, color }) => {
    context.beginPath();
    values.forEach((value, index) => {
      const y = padding.top + innerHeight - (value / highestValue) * innerHeight;
      if (index === 0) {
        context.moveTo(xPositions[index], y);
      } else {
        context.lineTo(xPositions[index], y);
      }
    });
    context.lineTo(xPositions[4], padding.top + innerHeight);
    context.lineTo(xPositions[0], padding.top + innerHeight);
    context.closePath();
    context.globalAlpha = 0.09;
    context.fillStyle = color;
    context.fill();

    context.globalAlpha = 1;
    context.beginPath();
    values.forEach((value, index) => {
      const y = padding.top + innerHeight - (value / highestValue) * innerHeight;
      if (index === 0) {
        context.moveTo(xPositions[index], y);
      } else {
        context.lineTo(xPositions[index], y);
      }
    });
    context.strokeStyle = color;
    context.lineWidth = 2;
    context.stroke();

    values.forEach((value, index) => {
      const y = padding.top + innerHeight - (value / highestValue) * innerHeight;
      context.beginPath();
      context.arc(xPositions[index], y, 3, 0, Math.PI * 2);
      context.fillStyle = color;
      context.fill();
    });
  });

  context.fillStyle = textColor;
  const weekLabels = ['1–7', '8–14', '15–21', '22–28', '29–31'];
  weekLabels.forEach((label, index) => {
    if (index === 0) {
      context.textAlign = 'left';
    } else if (index === weekLabels.length - 1) {
      context.textAlign = 'right';
    } else {
      context.textAlign = 'center';
    }
    context.fillText(label, xPositions[index], chartHeight - 7);
  });
}
function transactionsPage() {
  const periodItems = transactionsForSelectedPeriod();
  const items = state.txFilter === 'all'
    ? periodItems
    : periodItems.filter((transaction) => transaction.kind === state.txFilter);
  const validation = periodValidationMessage();
  const periodError = validation
    ? `<div class="period-error" role="status">${esc(validation)}</div>`
    : '';
  const resultCount = `${items.length} lançamento${items.length === 1 ? '' : 's'}`;

  return `
    <div class="heading-row">
      <div>
        <div class="eyebrow">Entradas e saídas</div>
        <h1>Lançamentos</h1>
        <p>Acompanhe cada movimento do seu dinheiro.</p>
      </div>
      <button class="button" id="add-entry">＋ Novo lançamento</button>
    </div>

    ${periodControls()}
    ${periodError}

    <div class="filter-row">
      <select id="tx-filter" class="select-mini">
        <option value="all" ${state.txFilter === 'all' ? 'selected' : ''}>Todos os tipos</option>
        <option value="expense" ${state.txFilter === 'expense' ? 'selected' : ''}>Despesas</option>
        <option value="income" ${state.txFilter === 'income' ? 'selected' : ''}>Receitas</option>
      </select>
      <span style="color:var(--muted);font-size:11px">
        ${resultCount} · ${esc(selectedPeriodLabel())}
      </span>
    </div>

    <article class="card page-panel">
      ${recentTable(items, true)}
    </article>`;
}
function daysUntil(isoDate) {
  const today = new Date(`${localDate(new Date())}T12:00:00`);
  return Math.round((new Date(`${isoDate}T12:00:00`) - today) / 86400000);
}
function dueLabel(days) {
  if (days < 0) return `Atrasada há ${-days} ${days === -1 ? 'dia' : 'dias'}`;
  if (days === 0) return 'Vence hoje';
  if (days === 1) return 'Vence amanhã';
  return `Vence em ${days} dias`;
}
function plannedPage() {
  const planned = state.data.planned || [];
  const total = planned.reduce((sum, item) => sum + Number(item.amount), 0);
  const withoutValue = planned.filter(item => Number(item.amount) === 0).length;
  const withoutText = withoutValue ? ` · ${withoutValue} ${withoutValue === 1 ? 'conta' : 'contas'} sem valor definido` : '';
  const plannedRows = planned.map(item => {
    const days = daysUntil(item.due_on);
    const [icon, color] = categories[item.category] || categories.Outros;
    const fixedTag = item.recurring ? '<span class="planned-tag">Fixa mensal</span>' : '';
    return `<tr><td><span class="transaction-name"><span class="category-badge" style="color:${color}">${icon}</span>${esc(item.title)}${fixedTag}</span></td><td class="muted">${esc(item.category)}</td><td class="${days < 0 ? 'negative' : 'muted'}">${datePt(item.due_on)} · ${dueLabel(days)}</td><td class="amount">${Number(item.amount) > 0 ? money(item.amount) : '<span class="muted">A definir</span>'}</td><td class="table-action planned-actions"><button class="button sm" type="button" data-pay-planned="${item.id}">Paguei</button><button class="button ghost sm" type="button" data-edit-planned="${item.id}">Editar</button><button class="button ghost sm" type="button" data-delete-planned="${item.id}">${item.recurring ? 'Encerrar' : 'Excluir'}</button></td></tr>`;
  }).join('') || '<tr><td class="table-empty" colspan="5">Nenhuma despesa prevista. Cadastre contas que ainda vão vencer, como a fatura do cartão ou o aluguel.</td></tr>';
  return `
    <div class="heading-row">
      <div>
        <div class="eyebrow">Contas a pagar</div>
        <h1>Despesas previstas</h1>
        <p>Total previsto: ${money(total)}${withoutText}</p>
      </div>
      <button class="button" id="add-planned">＋ Nova despesa prevista</button>
    </div>
    <div class="insight planned-note">
      <span class="insight-icon">✉</span>
      <div>
        <strong>Lembretes por e-mail</strong>
        <p>Você recebe um e-mail um dia antes e no dia do vencimento de cada conta.</p>
      </div>
    </div>
    <article class="card page-panel planned-card">
      <div class="card-head"><div><h2>Próximas contas</h2><p>Ao clicar em Paguei, a conta entra nos lançamentos e sai do saldo. As fixas voltam para o mês seguinte.</p></div></div>
      <div class="table-wrap"><table><thead><tr><th>Descrição</th><th>Categoria</th><th>Vencimento</th><th style="text-align:right">Valor</th><th class="table-action">Ações</th></tr></thead><tbody>${plannedRows}</tbody></table></div>
    </article>`;
}
const percentText = value => `${Number(value).toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}%`;
function timeAgo(isoDate) {
  const minutes = Math.max(0, Math.round((Date.now() - new Date(isoDate)) / 60000));
  if (minutes < 60) return `há ${minutes} min`;
  if (minutes < 1440) return `há ${Math.round(minutes / 60)} h`;
  return datePt(localDate(new Date(isoDate)));
}
function marketContent() {
  const market = state.market;
  if (!market) {
    return `<div class="table-empty">${state.marketError ? 'Não foi possível carregar os dados agora. Tentando de novo em instantes…' : 'Carregando cotações e notícias…'}</div>`;
  }
  const quotes = (market.quotes || []).map(quote => {
    const up = quote.change >= 0;
    return `<article class="card stat"><div class="stat-label"><span class="stat-glyph">${quote.code === 'BTC' ? '₿' : quote.code === 'EUR' ? '€' : '$'}</span>${esc(quote.name)}</div><div class="stat-value">${money(quote.value)}</div><div class="stat-note ${up ? 'positive' : 'negative'}">${up ? '▲' : '▼'} ${percentText(Math.abs(quote.change))} hoje</div>${quote.high ? `<small class="market-range">Mín. ${money(quote.low)} · Máx. ${money(quote.high)}</small>` : ''}</article>`;
  }).join('') || '<p class="muted">Cotações indisponíveis no momento.</p>';
  const indicators = (market.indicators || []).map(item => `<article class="card stat"><div class="stat-label"><span class="stat-glyph">%</span>${esc(item.name)}</div><div class="stat-value">${percentText(item.value)}</div><div class="stat-note">${esc(item.unit.replace('% ', ''))}</div><small class="market-range">${esc(item.about)}</small></article>`).join('') || '<p class="muted">Indicadores indisponíveis no momento.</p>';
  const find = name => (market.indicators || []).find(item => item.name.startsWith(name));
  const cdi = find('CDI'), selic = find('Selic'), ipca = find('Inflação');
  let simulator = '';
  if (cdi && selic && ipca) {
    const savingsRate = selic.value > 8.5 ? (Math.pow(1.005, 12) - 1) * 100 : selic.value * 0.7;
    const rows = [['No CDI (CDB, Tesouro Selic)', cdi.value], ['Na poupança', savingsRate], ['A inflação leva', ipca.value]]
      .map(([label, rate]) => `<div class="market-row"><span>${label}</span><strong>${money(1000 * rate / 100)}</strong></div>`).join('');
    simulator = `<article class="card page-panel market-card"><div class="card-head"><div><h2>Quanto rendem R$ 1.000 em 1 ano</h2><p>Valores aproximados, sem descontar impostos.</p></div></div>${rows}<p class="field-help">Com o CDI em ${percentText(cdi.value)} e a inflação em ${percentText(ipca.value)}, o ganho real fica em torno de ${percentText(cdi.value - ipca.value)} ao ano.</p></article>`;
  }
  const news = (market.news || []).map(item => `<li><a href="${esc(item.link)}" target="_blank" rel="noopener noreferrer">${esc(item.title)}</a><span>${esc(item.source)} · ${timeAgo(item.published)}</span></li>`).join('');
  const updated = new Date(market.updated_at).toLocaleTimeString('pt-BR');
  return `
    <p class="market-live"><span class="live-dot"></span>Ao vivo · atualizado às ${updated}${state.marketError ? ' · sem conexão, mostrando os últimos dados' : ''}</p>
    <h2 class="market-title">Cotações</h2>
    <section class="stats market-stats">${quotes}</section>
    <h2 class="market-title">Indicadores do Banco Central</h2>
    <section class="stats market-stats">${indicators}</section>
    ${simulator}
    <article class="card page-panel market-card"><div class="card-head"><div><h2>Notícias de economia</h2><p>Últimas manchetes do g1 e da InfoMoney</p></div></div><ul class="market-news">${news || '<li class="muted">Notícias indisponíveis no momento.</li>'}</ul></article>
    <p class="field-help">Fontes: ${(market.quotes || []).some(quote => quote.source === 'Binance') ? 'Binance (cotações aproximadas: o dólar usa a moeda digital USDT, que acompanha o dólar)' : 'AwesomeAPI (cotações)'}, Banco Central do Brasil (indicadores), g1 e InfoMoney (notícias). Informação educativa, não é recomendação de investimento.</p>`;
}
function marketPage() {
  if (!state.market) loadMarket();
  return `
    <div class="heading-row">
      <div>
        <div class="eyebrow">Economia em tempo real</div>
        <h1>Mercado</h1>
        <p>Cotações, juros, inflação e notícias. Atualiza sozinho enquanto a aba está aberta.</p>
      </div>
    </div>
    <div id="market-content">${marketContent()}</div>`;
}
async function loadMarket() {
  try {
    state.market = await api('/api/market');
    state.marketError = false;
  } catch {
    state.marketError = true;
  }
  const box = document.querySelector('#market-content');
  if (box) box.innerHTML = marketContent();
}
function activeGoals() {
  return state.data.goals.filter(goal => !goal.done);
}
function finishedGoalCard(goal) {
  const percent = Math.min(100, Math.round(goal.saved / goal.target * 100));
  return `
      <article class="card goal-card goal-finished">
        <div class="card-head">
          <span class="goal-icon">✓</span>
          <button class="button ghost sm" type="button" data-reopen-goal="${goal.id}">Reabrir</button>
        </div>
        <div class="eyebrow">Meta concluída</div>
        <h2 class="goal-card-title">${esc(goal.title)}</h2>
        <div class="goal-top">
          <strong>${money(goal.saved)}</strong>
          <span>meta de ${money(goal.target)}</span>
        </div>
        <div class="progress goal-card-progress">
          <span style="width:${percent}%"></span>
        </div>
        <div class="goal-meta">
          <span>${percent}% alcançado</span>
        </div>
      </article>`;
}
function goalsPage() {
  const finished = state.data.goals.filter(goal => goal.done).map(finishedGoalCard).join('');
  const cards = activeGoals().map((goal) => {
    const percent = Math.min(100, Math.round(goal.saved / goal.target * 100));
    const days = goal.due_on
      ? Math.ceil((new Date(`${goal.due_on}T12:00:00`) - new Date()) / 86400000)
      : null;
    const behind = days !== null
      && days > 0
      && percent < Math.max(5, Math.round((1 - days / 365) * 100));
    const dueText = goal.due_on
      ? `Previsão: ${datePt(goal.due_on)}`
      : 'Sem data limite definida';
    let daysText = 'No seu ritmo';
    if (percent >= 100) daysText = 'Meta alcançada';
    else if (days !== null && days >= 0) daysText = `${days} dias restantes`;
    else if (days !== null) daysText = 'Prazo encerrado';
    const warning = behind ? `
      <div class="insight goal-card-insight">
        <span class="insight-icon">⚑</span>
        <div>
          <strong>Revise seu ritmo</strong>
          <p>Seu progresso está abaixo do planejado para a data escolhida.</p>
        </div>
      </div>` : '';

    return `
      <article class="card goal-card">
        <div class="card-head">
          <span class="goal-icon">◎</span>
          <div class="goal-buttons">
            <button class="button sm" type="button" data-deposit-goal="${goal.id}">＋ Guardar</button>
            <button class="button ghost sm" type="button" data-edit-goal="${goal.id}">Editar</button>
            <button class="button ghost sm" type="button" data-finish-goal="${goal.id}">Finalizar</button>
          </div>
        </div>
        <div class="eyebrow">${daysText}</div>
        <h2 class="goal-card-title">${esc(goal.title)}</h2>
        <p class="goal-card-date">${dueText}</p>
        <div class="goal-top">
          <strong>${money(goal.saved)}</strong>
          <span>meta de ${money(goal.target)}</span>
        </div>
        <div class="progress goal-card-progress">
          <span style="width:${percent}%"></span>
        </div>
        <div class="goal-meta">
          <span>${percent}% concluído</span>
          <span>${money(Math.max(0, goal.target - goal.saved))} para alcançar</span>
        </div>
        ${warning}
      </article>`;
  }).join('');

  const emptyMessage = `
    <article class="card page-panel goal-empty">
      <div>
        <span class="goal-icon goal-empty-icon">◎</span>
        <h2 class="goal-empty-title">Todo plano começa com um primeiro passo</h2>
        <p class="goal-empty-copy">Crie uma meta para acompanhar o progresso dos seus planos.</p>
        <button class="button" id="create-first-goal">＋ Criar minha primeira meta</button>
      </div>
    </article>`;

  return `
    <div class="heading-row">
      <div>
        <div class="eyebrow">Planos que importam</div>
        <h1>Metas financeiras</h1>
        <p>Transforme seus planos em pequenas conquistas.</p>
      </div>
      <button class="button" id="add-goal">＋ Nova meta</button>
    </div>
    <section class="bottom-grid">
      ${cards || emptyMessage}
    </section>
    ${finished ? `<h2 class="goals-finished-title">Metas concluídas</h2><section class="bottom-grid">${finished}</section>` : ''}`;
}
function profilePage() {
  const themeOptions = `
    <div class="theme-options">
      <button class="theme-choice ${state.user.theme === 'dark' ? 'active' : ''}" data-theme-choice="dark">☾ Escuro</button>
      <button class="theme-choice ${state.user.theme === 'light' ? 'active' : ''}" data-theme-choice="light">☼ Claro</button>
    </div>`;
  const colorNames = {
    violet: 'Roxo',
    blue: 'Azul',
    green: 'Verde',
    rose: 'Rosa',
    amber: 'Âmbar'
  };
  const colorOptions = Object.entries(accents).map(([key, color]) => {
    const selected = state.user.accent === key;
    return `
      <label class="swatch ${selected ? 'selected' : ''}"
        style="background:${color}"
        title="${colorNames[key]}">
        <input type="radio" name="accent" value="${key}"
          ${selected ? 'checked' : ''} aria-label="${colorNames[key]}">
      </label>`;
  }).join('');

  return `
    <div class="heading-row">
      <div>
        <div class="eyebrow">Suas preferências</div>
        <h1>Perfil e aparência</h1>
        <p>Personalize seu espaço e atualize seus dados.</p>
      </div>
      <button class="button ghost profile-signout" id="profile-logout">Sair da conta ↗</button>
    </div>

    <section class="bottom-grid">
      <article class="card">
        <div class="card-head">
          <div>
            <h2>Seus dados</h2>
            <p>As informações do seu planejamento</p>
          </div>
        </div>
        <div style="display:grid;gap:13px">
          <div>
            <div class="stat-label">Nome</div>
            <strong>${esc(state.user.name)}</strong>
          </div>
          <div>
            <div class="stat-label">E-mail</div>
            <strong>${esc(state.user.email)}</strong>
          </div>
          <div>
            <div class="stat-label">Salário fixo mensal</div>
            <strong>${money(state.user.salary)}</strong>
          </div>
          <button class="button" id="edit-profile" style="justify-self:start;margin-top:4px">
            Editar meus dados <span>→</span>
          </button>
        </div>
      </article>

      <article class="card">
        <div class="card-head">
          <div>
            <h2>Aparência</h2>
            <p>Deixe o painel com a sua cara</p>
          </div>
        </div>
        <div class="field">
          <label>Tema</label>
          ${themeOptions}
        </div>
        <div class="field" style="margin-top:20px">
          <label>Cor predominante</label>
          <div class="color-options">${colorOptions}</div>
          <div class="field-help">A cor escolhida também aparece nos destaques e gráficos.</div>
        </div>
      </article>
    </section>

    <section class="card" style="margin-top:15px">
      <div class="card-head">
        <div>
          <h2>Sobre o MindFinance</h2>
          <p>Um projeto acadêmico de organização financeira pessoal.</p>
        </div>
      </div>
      <p style="color:var(--muted);font-size:12px;line-height:1.7;margin:0">
        Registre sua renda mensal, despesas fixas e compras do dia a dia. Acompanhe as categorias que mais pesam,
        veja o avanço das suas metas e ajuste seu planejamento sempre que precisar.
      </p>
    </section>`;
}
let marketTimer = null;
function render() {
  unlockClicks();
  clearInterval(marketTimer);
  if (state.user && state.page === 'market') marketTimer = setInterval(loadMarket, 30000);
  if(!state.user) {
    authPage('welcome');
    return
  }
  applyPrefs(state.user);
  const content=state.page==='overview'?overview():state.page==='transactions'?transactionsPage():state.page==='spending'?spendingPage():state.page==='planned'?plannedPage():state.page==='market'?marketPage():state.page==='goals'?goalsPage():profilePage();
  shell(content);
  if(state.page==='overview') {
    drawFlow();
  }
  document.querySelector('#add-entry')?.addEventListener('click',()=>entryModal());
  document.querySelector('#add-spending-entry')?.addEventListener('click',()=>entryModal());
  document.querySelectorAll('[data-delete-entry]').forEach(button=>button.addEventListener('click',()=>{
    const transaction=state.data.transactions.find(item=>String(item.id)===button.dataset.deleteEntry);
    if(transaction)deleteEntry(transaction)
  }));
  document.querySelectorAll('[data-edit-entry]').forEach(button=>button.addEventListener('click',()=>{
    const transaction=state.data.transactions.find(item=>String(item.id)===button.dataset.editEntry);
    if(transaction)entryModal(transaction)
  }));
  document.querySelector('#period-mode')?.addEventListener('change',event=> {
    state.periodMode=event.currentTarget.value;
    render()
  });
  const completeYear=value=> {
    const year=Number(String(value).slice(0,4));
    return /^\d{4}-/.test(value)&&year>=1900&&year<=2100
  };
  document.querySelector('#period-month')?.addEventListener('change',event=> {
    const value=event.currentTarget.value;
    if(!completeYear(value))return;
    state.periodMonth=value;
    render()
  });
  document.querySelector('#period-year')?.addEventListener('change',event=> {
    const year=event.currentTarget.value;
    if(/^\d{4}$/.test(year))state.periodYear=year;
    render()
  });
  document.querySelector('#period-start')?.addEventListener('change',event=> {
    const value=event.currentTarget.value;
    if(!completeYear(value))return;
    state.periodStart=value;
    render()
  });
  document.querySelector('#period-end')?.addEventListener('change',event=> {
    const value=event.currentTarget.value;
    if(!completeYear(value))return;
    state.periodEnd=value;
    render()
  });
  document.querySelector('#all-spending')?.addEventListener('click',()=> {
    state.page='spending';
    render()
  });
  document.querySelector('#all-transactions')?.addEventListener('click',()=> {
    state.page='transactions';
    render()
  });
  document.querySelector('#all-goals')?.addEventListener('click',()=> {
    state.page='goals';
    render()
  });
  document.querySelectorAll('#add-goal, #create-first-goal').forEach(button=>button.addEventListener('click',()=>goalModal()));
  document.querySelectorAll('[data-edit-goal]').forEach(button=>button.addEventListener('click',()=>{
    const goal=state.data.goals.find(item=>String(item.id)===button.dataset.editGoal);
    if(goal)goalModal(goal)
  }));
  document.querySelector('#add-planned')?.addEventListener('click', () => plannedModal());
  document.querySelectorAll('[data-pay-planned]').forEach(button => button.addEventListener('click', () => plannedAction(button.dataset.payPlanned, 'pay')));
  document.querySelectorAll('[data-edit-planned]').forEach(button => button.addEventListener('click', () => {
    const item = state.data.planned.find(planned => String(planned.id) === button.dataset.editPlanned);
    if (item) plannedModal(item);
  }));
  document.querySelectorAll('[data-delete-planned]').forEach(button => button.addEventListener('click', () => plannedAction(button.dataset.deletePlanned, 'delete')));
  document.querySelectorAll('[data-finish-goal]').forEach(button => button.addEventListener('click', () => {
    const goal = state.data.goals.find(item => String(item.id) === button.dataset.finishGoal);
    if (goal && confirm(`Finalizar a meta "${goal.title}"? Ela vai para Metas concluídas e não recebe mais valores. O que você já guardou continua registrado.`)) finishGoal(goal, true);
  }));
  document.querySelectorAll('[data-reopen-goal]').forEach(button => button.addEventListener('click', () => {
    const goal = state.data.goals.find(item => String(item.id) === button.dataset.reopenGoal);
    if (goal) finishGoal(goal, false);
  }));
  document.querySelectorAll('[data-deposit-goal]').forEach(button=>button.addEventListener('click',()=>{
    const goal=state.data.goals.find(item=>String(item.id)===button.dataset.depositGoal);
    if(goal)depositModal(goal)
  }));
  document.querySelector('#tx-filter')?.addEventListener('change',e=> {
    state.txFilter=e.target.value;
    render()
  });
  document.querySelector('#edit-profile')?.addEventListener('click',profileModal);
  document.querySelector('#profile-logout')?.addEventListener('click',logoutSession);
  document.querySelectorAll('[data-theme-choice]').forEach(b=>b.addEventListener('click',()=>saveSettings({
    theme:b.dataset.themeChoice
  })));
  document.querySelectorAll('input[name="accent"]').forEach(b=>b.addEventListener('change',()=>saveSettings({
    accent:b.value
  })));

}
function resizeCharts() {
  if(state.user&&state.page==='overview') {
    drawFlow()
  }
}
function setModal(id,html) {
  const d=document.querySelector(id);
  d.innerHTML=`<div class="modal-inner">${html}</div>`;
  d.showModal();
  d.querySelector('.modal-close').addEventListener('click',()=>d.close());
  d.onclick=e=> {
    if(e.target===d)d.close()
  };
  return d
}
async function deleteEntry(transaction) {
  const isGoal = transaction.category === 'Metas';
  const question = isGoal
    ? `Excluir ${money(transaction.amount)} guardado na meta "${transaction.title.slice(6)}"? O valor sai da meta e volta para o seu saldo.`
    : `Excluir o lançamento "${transaction.title}" de ${money(transaction.amount)}? Essa ação não pode ser desfeita.`;
  if (!confirm(question)) return false;
  try {
    await api(`/api/transactions/${transaction.id}/delete`, { method: 'POST', body: '{}' });
    await refresh();
    notify(isGoal ? 'Valor retirado da meta.' : 'Lançamento excluído.');
    return true;
  } catch (error) {
    notify(error.message);
    return false;
  }
}
function entryModal(transaction = null) {
  const editing = Boolean(transaction);
  const title = editing ? 'Editar lançamento' : 'Novo lançamento';
  const submitLabel = editing ? 'Salvar alterações' : 'Salvar lançamento';
  const d = setModal('#entry-dialog', `<div class="modal-head"><h2>${title}</h2><button class="modal-close" aria-label="Fechar">×</button></div><form id="entry-form"><div class="form-grid"><div class="field"><label>Tipo</label><select name="kind" id="entry-kind"><option value="expense" ${transaction?.kind === 'expense' ? 'selected' : ''}>Despesa</option><option value="income" ${transaction?.kind === 'income' ? 'selected' : ''}>Receita</option></select></div><div class="field"><label>Valor em reais</label><div class="input-prefix"><span>R$</span><input type="text" inputmode="decimal" data-money-input name="amount" placeholder="0,00" value="${transaction ? Number(transaction.amount) : ''}" required autocomplete="off"></div></div><div class="field wide"><label>Descrição</label><input name="title" placeholder="Ex.: mercado, aluguel, salário" value="${esc(transaction?.title || '')}" required maxlength="100"></div><div class="field"><label>Categoria</label><select name="category" id="entry-category"></select></div><div class="field"><label>Data</label><input type="date" name="happened_on" value="${esc(transaction?.happened_on || localDate(new Date()))}" required></div><label class="check-line field wide" id="recurring-wrap"><input type="checkbox" name="recurring" value="1" ${transaction?.recurring ? 'checked' : ''}> Despesa fixa mensal</label></div><div class="modal-actions">${editing ? '<button type="button" class="button ghost delete-entry">Excluir lançamento</button>' : ''}<button type="button" class="button secondary cancel-modal">Cancelar</button><button class="button" type="submit">${submitLabel}</button></div></form>`);
  bindMoneyInputs(d);
  const kind = d.querySelector('#entry-kind');
  const category = d.querySelector('#entry-category');
  const recurring = d.querySelector('#recurring-wrap');
  function updateCategories() {
    const options = kind.value === 'expense'
      ? ['Moradia', 'Mercado', 'Transporte', 'Assinaturas', 'Lazer', 'Saúde', 'Educação', 'Outros']
      : ['Salário', 'Extra', 'Outros'];
    const selectedCategory = transaction?.kind === kind.value ? transaction.category : null;
    if (selectedCategory && !options.includes(selectedCategory)) options.push(selectedCategory);
    category.innerHTML = options.map(option => `<option value="${esc(option)}">${esc(option)}</option>`).join('');
    if (selectedCategory) category.value = selectedCategory;
    recurring.hidden = kind.value === 'income';
  }
  kind.addEventListener('change', updateCategories);
  updateCategories();
  d.querySelector('.cancel-modal').addEventListener('click', () => d.close());
  d.querySelector('.delete-entry')?.addEventListener('click', async () => {
    if (await deleteEntry(transaction)) d.close();
  });
  d.querySelector('form').addEventListener('submit', async event => {
    event.preventDefault();
    const formData = new FormData(event.currentTarget);
    const payload = normalizeMoneyFields(Object.fromEntries(formData.entries()), ['amount']);
    payload.recurring = kind.value === 'expense' && formData.get('recurring') === '1';
    try {
      await api(editing ? `/api/transactions/${transaction.id}` : '/api/transactions', {
        method: editing ? 'PATCH' : 'POST',
        body: JSON.stringify(payload)
      });
      d.close();
      await refresh();
      notify(editing ? 'Lançamento atualizado.' : 'Lançamento salvo.');
    } catch (error) {
      notify(error.message);
    }
  });
}
function goalModal(goal = null) {
  const editing = Boolean(goal);
  const heading = editing ? 'Editar meta' : 'Nova meta';
  const submitLabel = editing ? 'Salvar alterações' : 'Criar meta';
  const d = setModal('#goal-dialog', `<div class="modal-head"><h2>${heading}</h2><button class="modal-close" aria-label="Fechar">×</button></div><form id="goal-form"><div class="form-grid"><div class="field wide"><label>O que você quer conquistar?</label><input name="title" placeholder="Ex.: viagem, notebook, reserva" maxlength="100" value="${esc(goal?.title || '')}" required></div><div class="field"><label>Valor da meta, em reais</label><div class="input-prefix"><span>R$</span><input type="text" inputmode="decimal" data-money-input name="target" placeholder="0,00" value="${goal ? Number(goal.target) : ''}" required autocomplete="off"></div></div><div class="field"><label>Já guardou, em reais</label><div class="input-prefix"><span>R$</span><input type="text" inputmode="decimal" data-money-input name="saved" value="${goal ? Number(goal.saved) : 0}" autocomplete="off"></div></div><div class="field wide"><label>Quando pretende alcançar? (opcional)</label><input type="date" name="due_on" value="${esc(goal?.due_on || '')}"></div></div><div class="modal-actions"><button type="button" class="button secondary cancel-modal">Cancelar</button><button class="button">${submitLabel}</button></div></form>`);
  bindMoneyInputs(d);
  d.querySelector('.cancel-modal').addEventListener('click', () => d.close());
  d.querySelector('form').addEventListener('submit', async event => {
    event.preventDefault();
    const payload = normalizeMoneyFields(Object.fromEntries(new FormData(event.currentTarget)), ['target', 'saved']);
    try {
      await api(editing ? `/api/goals/${goal.id}` : '/api/goals', {
        method: editing ? 'PATCH' : 'POST',
        body: JSON.stringify(payload)
      });
      d.close();
      await refresh();
      notify(editing ? 'Meta atualizada.' : 'Sua meta foi criada.');
    } catch (error) {
      notify(error.message);
    }
  });
}
async function plannedAction(id, action) {
  const item = state.data.planned.find(planned => String(planned.id) === String(id));
  if (action === 'pay' && item && Number(item.amount) === 0) {
    plannedModal(item);
    notify('Informe o valor da conta antes de marcar como paga.');
    return;
  }
  const question = item?.recurring
    ? `Encerrar a despesa fixa "${item.title}"? Ela deixa de aparecer nos próximos meses e para de gerar lembretes. Os pagamentos já feitos continuam nos lançamentos.`
    : 'Excluir esta despesa prevista?';
  if (action === 'delete' && !confirm(question)) return;
  try {
    await api(`/api/planned/${id}/${action}`, { method: 'POST', body: '{}' });
    await refresh();
    if (action === 'pay') notify('Despesa paga e registrada nos lançamentos.');
    else notify(item?.recurring ? 'Despesa fixa encerrada.' : 'Despesa prevista excluída.');
  } catch (error) {
    notify(error.message);
  }
}
function plannedModal(item = null) {
  const editing = Boolean(item);
  const options = ['Moradia', 'Mercado', 'Transporte', 'Assinaturas', 'Lazer', 'Saúde', 'Educação', 'Outros']
    .map(option => `<option value="${option}" ${item?.category === option ? 'selected' : ''}>${option}</option>`).join('');
  const amount = item && Number(item.amount) > 0 ? Number(item.amount) : '';
  const d = setModal('#entry-dialog', `<div class="modal-head"><h2>${editing ? 'Editar despesa prevista' : 'Nova despesa prevista'}</h2><button class="modal-close" aria-label="Fechar">×</button></div><form id="planned-form"><div class="form-grid"><div class="field wide"><label>Descrição</label><input name="title" placeholder="Ex.: fatura do cartão" maxlength="100" value="${esc(item?.title || '')}" required></div><div class="field"><label>Valor em reais (opcional)</label><div class="input-prefix"><span>R$</span><input type="text" inputmode="decimal" data-money-input name="amount" placeholder="A definir" value="${amount}" autocomplete="off"></div></div><div class="field"><label>Vencimento</label><input type="date" name="due_on" value="${esc(item?.due_on || '')}" required></div><div class="field wide"><label>Categoria</label><select name="category">${options}</select></div><label class="check-line field wide"><input type="checkbox" name="recurring" value="1" ${item?.recurring ? 'checked' : ''}> Repete todo mês (despesa fixa)</label></div><p class="field-help">Ainda não sabe o valor, como numa fatura de cartão? Deixe em branco e preencha depois em Editar. Uma conta fixa criada sem valor volta sem valor no mês seguinte. Você recebe um lembrete por e-mail um dia antes e no dia do vencimento.</p><div class="modal-actions"><button type="button" class="button secondary cancel-modal">Cancelar</button><button class="button">${editing ? 'Salvar alterações' : 'Salvar despesa'}</button></div></form>`);
  bindMoneyInputs(d);
  d.querySelector('.cancel-modal').addEventListener('click', () => d.close());
  d.querySelector('form').addEventListener('submit', async event => {
    event.preventDefault();
    const payload = normalizeMoneyFields(Object.fromEntries(new FormData(event.currentTarget)), ['amount']);
    payload.recurring = payload.recurring === '1';
    try {
      await api(editing ? `/api/planned/${item.id}` : '/api/planned', {
        method: editing ? 'PATCH' : 'POST',
        body: JSON.stringify(payload)
      });
      d.close();
      await refresh();
      notify(editing ? 'Despesa prevista atualizada.' : 'Despesa prevista salva.');
    } catch (error) {
      notify(error.message);
    }
  });
}
async function finishGoal(goal, done) {
  try {
    await api(`/api/goals/${goal.id}/finish`, { method: 'POST', body: JSON.stringify({ done }) });
    await refresh();
    notify(done ? 'Meta finalizada. Parabéns pela conquista!' : 'Meta reaberta.');
  } catch (error) {
    notify(error.message);
  }
}
async function depositGoal(goal, amount) {
  await api(`/api/goals/${goal.id}/deposit`, {
    method: 'POST',
    body: JSON.stringify({ amount })
  });
  await refresh();
}
function depositModal(goal) {
  const d = setModal('#goal-dialog', `<div class="modal-head"><h2>Guardar na meta</h2><button class="modal-close" aria-label="Fechar">×</button></div><form id="deposit-form"><p class="field-help">${esc(goal.title)}: ${money(goal.saved)} de ${money(goal.target)}. O valor sai do seu saldo e aparece nos lançamentos como Metas.</p><div class="field"><label>Quanto você quer guardar?</label><input name="amount" data-money-input inputmode="decimal" placeholder="0,00" required></div><div class="modal-actions"><button type="button" class="button secondary cancel-modal">Cancelar</button><button class="button">Guardar</button></div></form>`);
  bindMoneyInputs(d);
  d.querySelector('.cancel-modal').addEventListener('click', () => d.close());
  d.querySelector('form').addEventListener('submit', async event => {
    event.preventDefault();
    const amount = parseMoneyInput(new FormData(event.currentTarget).get('amount'));
    try {
      await depositGoal(goal, Number.isFinite(amount) ? amount : 0);
      d.close();
      notify(`${money(amount)} guardado na meta.`);
    } catch (error) {
      notify(error.message);
    }
  });
}
function profileModal() {
  const d = setModal('#profile-dialog', `<div class="modal-head"><h2>Editar meus dados</h2><button class="modal-close" aria-label="Fechar">×</button></div><form id="profile-form"><div class="form-grid"><div class="field wide"><label>Nome</label><input name="name" value="${esc(state.user.name)}" required minlength="2"></div><div class="field wide"><label>Salário fixo mensal, em reais</label><div class="input-prefix"><span>R$</span><input name="salary" type="text" inputmode="decimal" data-money-input value="${state.user.salary}" required autocomplete="off"></div></div></div><div class="field-help">O salário é usado para comparar seus gastos com a renda mensal.</div><div class="modal-actions"><button type="button" class="button secondary cancel-modal">Cancelar</button><button class="button">Salvar dados</button></div></form>`);
  bindMoneyInputs(d);
  d.querySelector('.cancel-modal').addEventListener('click', () => d.close());
  d.querySelector('form').addEventListener('submit', async event => {
    event.preventDefault();
    const changes = normalizeMoneyFields(Object.fromEntries(new FormData(event.currentTarget)), ['salary']);
    if (await saveSettings(changes)) {
      d.close();
      notify('Perfil atualizado.');
    }
  });
}
async function saveSettings(changes) {
  try {
    const result=await api('/api/settings', {
      method:'PATCH',body:JSON.stringify({
        ...state.user,...changes
      })
    });
    state.user=result.user;
    applyPrefs(state.user);
    render();
    return true
  } catch(error) {
    notify(error.message);
    return false
  }
}
async function logoutSession() {
  try {
    await api('/api/logout', {
      method:'POST'
    });
  } catch(error) {
    notify(error.message);
    return
  }
  state.user=null;
  state.data=null;
  state.page='overview';
  state.assistantOpen=false;
  state.assistantMessages=[];
  authPage('welcome')
}
async function refresh() {
  const result=await api('/api/dashboard');
  state.user=result.user;
  state.data=result;
  render()
}
async function loadApp() {
  try {
    const session=await api('/api/session');
    if(!session.user) {
      state.user=null;
      authPage('welcome');
      return
    }
    if (state.user?.id !== session.user.id) {
      state.assistantOpen = false;
      state.assistantMessages = [];
    }
    state.user=session.user;
    await refresh()
  } catch(error) {
    state.user=null;
    authPage('welcome');
    const note=document.createElement('div');
    note.className='connection-note';
    note.innerHTML=`<strong>Falta iniciar o servidor do projeto.</strong><span>${esc(error.message)}</span>`;
    document.querySelector('.landing-page')?.prepend(note)
  }
}
window.addEventListener('resize',resizeCharts);
loadApp();

