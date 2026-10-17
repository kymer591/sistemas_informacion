(function () {
    function inicializar(root) {
        root.querySelectorAll('select[data-personal-autocomplete]').forEach(function (select) {
            if (select.dataset.autocompleteReady) return;
            select.dataset.autocompleteReady = '1';

            const wasRequired = select.required;
            const parent = select.parentNode;
            const wrapper = document.createElement('div');
            wrapper.className = 'position-relative';
            parent.insertBefore(wrapper, select);
            wrapper.appendChild(select);
            select.classList.add('d-none');
            select.required = false;

            const input = document.createElement('input');
            input.type = 'search';
            input.id = select.id ? select.id + '_buscar' : '';
            input.className = 'form-control' + (select.classList.contains('is-invalid') ? ' is-invalid' : '');
            input.placeholder = 'Buscar por nombre, apellido, CI o código';
            input.autocomplete = 'off';
            input.setAttribute('role', 'combobox');
            input.setAttribute('aria-autocomplete', 'list');
            input.setAttribute('aria-expanded', 'false');
            input.required = wasRequired;
            const label = document.querySelector('label[for="' + CSS.escape(select.id) + '"]');
            if (label) label.htmlFor = input.id;

            const results = document.createElement('div');
            results.className = 'list-group position-absolute top-100 start-0 w-100 shadow d-none';
            results.style.zIndex = '1055';
            results.style.maxHeight = '18rem';
            results.style.overflowY = 'auto';
            wrapper.insertBefore(input, select);
            wrapper.insertBefore(results, select);

            const selected = select.selectedOptions[0];
            if (selected && selected.value) {
                input.value = selected.textContent.trim();
                input.required = false;
            }

            let timer;
            let controller;
            function cerrar() {
                results.classList.add('d-none');
                input.setAttribute('aria-expanded', 'false');
            }
            function limpiarSeleccion() {
                select.value = '';
                input.required = wasRequired;
                select.dispatchEvent(new Event('change', { bubbles: true }));
            }
            function elegir(item) {
                let option = Array.from(select.options).find(function (o) { return o.value === String(item.id); });
                if (!option) {
                    option = new Option(item.texto, item.id, true, true);
                    select.add(option);
                }
                option.selected = true;
                option.dataset.cargo = item.cargo || '';
                select.value = String(item.id);
                input.value = item.texto;
                input.required = false;
                select.dispatchEvent(new Event('change', { bubbles: true }));
                if (select.dataset.personalAutocompleteKind === 'firmante') {
                    const cargo = document.getElementById('id_firmante_cargo');
                    if (cargo && item.cargo) cargo.value = item.cargo;
                }
                cerrar();
            }
            function mostrar(items) {
                results.replaceChildren();
                if (!items.length) {
                    const empty = document.createElement('div');
                    empty.className = 'list-group-item small text-muted';
                    empty.textContent = 'No se encontraron coincidencias.';
                    results.appendChild(empty);
                } else {
                    items.forEach(function (item) {
                        const button = document.createElement('button');
                        button.type = 'button';
                        button.className = 'list-group-item list-group-item-action';
                        const title = document.createElement('span');
                        title.className = 'd-block';
                        title.textContent = item.texto + (item.firma ? ' · firma cargada' : '');
                        button.appendChild(title);
                        if (item.detalle) {
                            const detail = document.createElement('small');
                            detail.className = 'text-muted d-block';
                            detail.textContent = item.detalle;
                            button.appendChild(detail);
                        }
                        button.addEventListener('click', function () { elegir(item); });
                        results.appendChild(button);
                    });
                }
                results.classList.remove('d-none');
                input.setAttribute('aria-expanded', 'true');
            }

            input.addEventListener('input', function () {
                limpiarSeleccion();
                clearTimeout(timer);
                if (controller) controller.abort();
                const consulta = input.value.trim();
                if (consulta.length < 2) { cerrar(); return; }
                timer = setTimeout(function () {
                    controller = new AbortController();
                    const url = new URL(select.dataset.personalAutocomplete, window.location.origin);
                    url.searchParams.set('q', consulta);
                    if (select.dataset.personalAutocompleteKind) {
                        url.searchParams.set('tipo', select.dataset.personalAutocompleteKind);
                    }
                    fetch(url, { headers: { 'X-Requested-With': 'XMLHttpRequest' }, signal: controller.signal })
                        .then(function (response) {
                            if (!response.ok) throw new Error('No se pudo realizar la búsqueda.');
                            return response.json();
                        })
                        .then(function (data) { mostrar(data.results || []); })
                        .catch(function (error) {
                            if (error.name !== 'AbortError') cerrar();
                        });
                }, 250);
            });
            input.addEventListener('keydown', function (event) {
                if (event.key === 'Escape') cerrar();
                if (event.key === 'ArrowDown') {
                    const first = results.querySelector('button');
                    if (first) { event.preventDefault(); first.focus(); }
                }
            });
            input.addEventListener('blur', function () {
                setTimeout(function () {
                    if (!wrapper.contains(document.activeElement)) cerrar();
                }, 150);
            });
        });
    }

    function iniciar() {
        inicializar(document);
        new MutationObserver(function (mutations) {
            mutations.forEach(function (mutation) {
                mutation.addedNodes.forEach(function (node) {
                    if (node.nodeType === Node.ELEMENT_NODE) inicializar(node);
                });
            });
        }).observe(document.body, { childList: true, subtree: true });
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', iniciar);
    } else {
        iniciar();
    }
})();
