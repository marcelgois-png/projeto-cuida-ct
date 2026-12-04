/* Barra de filtros no padrão dos painéis do CT.
 *
 * Em cada formulário de filtro, acrescenta uma linha com:
 *   botão "Filtros" (recolhe/abre os campos, com contador) → uma etiqueta por
 *   filtro ativo (rótulo + valor + ×) → "Limpar filtros".
 * Funciona com formulários htmx (dispara "change") e com GET comum (envia).
 * Refaz a linha depois de cada troca do htmx, porque o servidor devolve o
 * formulário novo.
 */
(function () {
  'use strict';

  var SELETOR = 'form.uniform-filter-form, form#home-req-filters, form#home-proc-filters, form#orcamento-filters, form[data-filtros]';
  var IGNORAR = { sort: 1, dir: 1, page: 1, csrfmiddlewaretoken: 1 };
  var SVG = {
    filtro: 'M3 5h18l-7 8v6l-4 2v-8z',
    chevron: 'M6 9l6 6 6-6',
    fechar: 'M6 6l12 12M18 6L6 18'
  };

  function icone(nome, classe) {
    return '<svg class="' + (classe || 'ic') + '" viewBox="0 0 24 24" aria-hidden="true"><path d="' + SVG[nome] + '"/></svg>';
  }

  function texto(el) {
    return (el.textContent || '').replace(/\s+/g, ' ').trim();
  }

  function rotulo(campo) {
    if (campo.id) {
      var porId = document.querySelector('label[for="' + campo.id + '"]');
      if (porId) return texto(porId);
    }
    var caixa = campo.parentElement;
    for (var i = 0; caixa && i < 3; i += 1, caixa = caixa.parentElement) {
      var lab = caixa.querySelector('label, .form-label');
      if (lab && !lab.contains(campo) && caixa.querySelectorAll('select, input:not([type=hidden])').length === 1) return texto(lab);
    }
    if (campo.placeholder) return 'Busca';
    return campo.name;
  }

  function valorVisivel(campo) {
    if (campo.tagName === 'SELECT') {
      var op = campo.options[campo.selectedIndex];
      return op ? texto(op) : campo.value;
    }
    return campo.value.trim();
  }

  function camposAtivos(form) {
    var lista = [];
    /* form.elements inclui campos ligados por atributo form="id" fora do <form>. */
    Array.prototype.forEach.call(form.elements, function (campo) {
      if (campo.tagName !== 'SELECT' && campo.tagName !== 'INPUT') return;
      if (!campo.name || IGNORAR[campo.name] || campo.disabled) return;
      if (campo.closest('.fl-linha')) return;
      var tipo = (campo.type || '').toLowerCase();
      if (tipo === 'hidden' || tipo === 'submit' || tipo === 'button') return;
      if (tipo === 'checkbox' || tipo === 'radio') { if (!campo.checked) return; }
      else if (!campo.value || !campo.value.trim()) return;
      lista.push(campo);
    });
    return lista;
  }

  function aplicar(form, campo) {
    if (form.hasAttribute('hx-get') || form.hasAttribute('hx-post')) {
      (campo || form).dispatchEvent(new Event('change', { bubbles: true }));
    } else if (typeof form.requestSubmit === 'function') {
      form.requestSubmit();
    } else {
      form.submit();
    }
  }

  function limparCampo(campo) {
    var tipo = (campo.type || '').toLowerCase();
    if (tipo === 'checkbox' || tipo === 'radio') campo.checked = false;
    else if (campo.tagName === 'SELECT') campo.selectedIndex = 0;
    else campo.value = '';
  }

  function chaveForm(form) {
    return 'cuida-filtros-' + (form.id || form.getAttribute('hx-get') || form.getAttribute('action') || location.pathname);
  }

  function montar(form) {
    /* Formulário vazio cujos campos ficam noutro bloco (atributo form="id"):
       a linha e o recolher vão para esse bloco, indicado em data-filtros-alvo. */
    var caixa = form;
    if (form.getAttribute('data-filtros-alvo')) {
      caixa = document.querySelector(form.getAttribute('data-filtros-alvo')) || form;
    }
    var antiga = caixa.querySelector(':scope > .fl-linha');
    if (antiga) antiga.remove();

    var ativos = camposAtivos(form);
    var linha = document.createElement('div');
    linha.className = 'fl-linha';

    var fechado = false;
    try { fechado = localStorage.getItem(chaveForm(form)) === '1'; } catch (e) {}
    caixa.classList.toggle('fl-fechado', fechado);

    var bt = document.createElement('button');
    bt.type = 'button';
    bt.className = 'fl-bt';
    bt.setAttribute('aria-expanded', String(!fechado));
    bt.innerHTML = icone('filtro') + 'Filtros' +
      (ativos.length ? '<span class="qt">' + ativos.length + '</span>' : '') +
      icone('chevron', 'ic chev');
    bt.addEventListener('click', function () {
      var agoraFechado = !caixa.classList.contains('fl-fechado');
      caixa.classList.toggle('fl-fechado', agoraFechado);
      bt.setAttribute('aria-expanded', String(!agoraFechado));
      try { localStorage.setItem(chaveForm(form), agoraFechado ? '1' : '0'); } catch (e) {}
    });
    linha.appendChild(bt);

    var chips = document.createElement('div');
    chips.className = 'chips';
    chips.setAttribute('aria-live', 'polite');
    if (!ativos.length) {
      chips.innerHTML = '<span class="fl-vazio">Nenhum filtro ativo · mostrando tudo</span>';
    }
    ativos.forEach(function (campo) {
      var chip = document.createElement('button');
      chip.type = 'button';
      chip.className = 'chip';
      var rot = rotulo(campo);
      chip.title = 'Tirar o filtro ' + rot;
      chip.innerHTML = '<small></small><span></span><span class="x">' + icone('fechar') + '</span>';
      chip.querySelector('small').textContent = rot;
      chip.querySelector('span').textContent = valorVisivel(campo);
      chip.addEventListener('click', function () {
        limparCampo(campo);
        aplicar(form, campo);
      });
      chips.appendChild(chip);
    });
    linha.appendChild(chips);

    if (ativos.length) {
      var limpar = document.createElement('button');
      limpar.type = 'button';
      limpar.className = 'limpar';
      limpar.textContent = 'Limpar filtros';
      limpar.addEventListener('click', function () {
        ativos.forEach(limparCampo);
        aplicar(form, ativos[0]);
      });
      linha.appendChild(limpar);
    }

    /* O título "Filtros" antigo vira a própria linha; um título com outra
       informação (ex.: contagem de requisições) fica e a linha vem logo abaixo. */
    var cabeca = caixa.querySelector(':scope > .uniform-filter-heading');
    if (cabeca && /^filtros$/i.test(texto(cabeca))) {
      cabeca.classList.add('fl-oculto');
      cabeca = null;
    }
    caixa.insertBefore(linha, cabeca ? cabeca.nextSibling : caixa.firstChild);
    caixa.classList.add('fl-pronto');
  }

  function varrer(raiz) {
    (raiz || document).querySelectorAll(SELETOR).forEach(montar);
    if (raiz && raiz.matches && raiz.matches(SELETOR)) montar(raiz);
  }

  document.addEventListener('DOMContentLoaded', function () { varrer(document); });
  document.body.addEventListener('htmx:afterSettle', function (evt) { varrer(evt.detail.elt ? evt.detail.elt.parentElement || document : document); });
  /* Busca digitada: atualiza as etiquetas sem esperar o servidor. */
  document.addEventListener('change', function (evt) {
    var form = evt.target.closest && evt.target.closest(SELETOR);
    if (form && !form.hasAttribute('hx-get')) montar(form);
  });

  window.CuidaFiltros = { montar: montar, varrer: varrer };
}());
