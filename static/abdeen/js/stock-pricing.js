(() => {
    const root = document.querySelector('#stock-pricing');
    if (!root) return;
    const records = root.querySelector('[data-records]');
    const add = root.querySelector('[data-add]');
    const total = root.querySelector('[name$="-TOTAL_FORMS"]');
    const initial = Number(root.querySelector('[name$="-INITIAL_FORMS"]').value);
    const max = Number(root.querySelector('[name$="-MAX_NUM_FORMS"]').value);
    const spares = [];

    // Integer cents and ten-thousandths of a percent avoid binary rounding drift.
    const halfUp = (n, d) => (2n * n + d) / (2n * d);
    const decimal = n => (n / 100n) + '.' + String(n % 100n).padStart(2, '0');
    function calculate(original, rate) {
        if (!rate) return original;
        // Divide directly to whole dinars before converting back to cents.
        return (original * (1000000n - rate) / 100000000n) * 100n;
    }

    function setup(card, index) {
        const field = name => card.querySelector('[name$="-' + name + '"]');
        const original = field('regular_price'), price = field('price'), discount = field('discount');
        const currency = field('price_currency');
        const presets = card.querySelector('.stock-presets');
        const preview = card.querySelector('.stock-preview');
        const [final, saved, effective] = preview.querySelectorAll('strong');
        let manual = !discount.value && !!price.value && price.value !== original.value;
        card.querySelector('[data-number]').textContent = index + 1;
        presets.hidden = false;

        function error(input, message) {
            input.parentElement.querySelector('small').textContent = message;
            input.setAttribute('aria-invalid', String(!!message || !!input.parentElement.querySelector('.errorlist')));
        }
        function read(input, places) {
            const value = input.value.trim();
            if (!value) return null;
            const [whole, fraction = ''] = value.split('.');
            if (!/^(?:\d+\.?\d*|\.\d+)$/.test(value) || fraction.length > places ||
                    whole.replace(/^0+/, '').length > (places === 2 ? 10 : 3)) {
                error(input, 'Enter a non-negative number with up to ' + places + ' decimal places.');
                return null;
            }
            return BigInt(whole + fraction.padEnd(places, '0'));
        }
        function refresh(recalculate = false) {
            const unit = ' ' + currency.value;
            card.querySelectorAll('[data-unit]').forEach(el => el.textContent = currency.value);
            preview.hidden = true;
            for (const input of [price, original, discount]) error(input, '');
            let base = read(original, 2);
            const rate = read(discount, 4);
            const invalidRate = rate >= 1000000n || (discount.value && rate === null);
            if (rate >= 1000000n) error(discount, 'Enter a discount below 100%.');
            if (base === 0n || (!original.value && discount.value)) error(original, 'Enter a positive original price.');
            if (recalculate && !manual) {
                price.value = base && !invalidRate ? decimal(calculate(base, rate)) : '';
            }
            const current = read(price, 2);
            if (!original.value && !discount.value) base = current;
            if (current === 0n) error(price, 'Price must be positive. Reduce the discount or enter a manual price.');
            if (base && current > base) error(price, 'Selling price cannot exceed the original price.');
            const valid = base && current && current <= base && !invalidRate;
            const difference = valid ? base - current : 0n;
            for (const button of presets.children) {
                const target = BigInt(button.dataset.rate);
                const selected = manual ? valid && difference * 100n === base * target :
                    !invalidRate && target * 10000n === (rate ?? 0n);
                button.setAttribute('aria-pressed', String(!!selected));
            }
            if (!valid) return;
            const badge = difference * 100n / base;
            preview.querySelector('s').textContent = difference ? decimal(base) + unit : '';
            final.textContent = decimal(current) + unit;
            preview.querySelector('b').textContent = badge ? badge + '% OFF' : '';
            saved.textContent = decimal(difference) + unit;
            effective.textContent = decimal(halfUp(difference * 10000n, base)) + '%';
            preview.hidden = false;
        }
        presets.addEventListener('click', event => {
            if (!event.target.matches('button')) return;
            discount.value = event.target.dataset.rate;
            manual = false;
            refresh(true);
        });
        discount.oninput = () => { manual = false; refresh(true); };
        price.oninput = () => { manual = true; discount.value = ''; refresh(); };
        original.oninput = () => refresh(true);
        currency.oninput = () => refresh();
        field('partner_sku').oninput = event => {
            card.querySelector('[data-sku]').textContent = event.target.value;
        };
        refresh(!!discount.value);
    }
    Array.from(records.children).forEach((card, index) => {
        setup(card, index);
        if (index >= initial && index > 0 && !card.querySelector('.errorlist') &&
            !Array.from(card.querySelectorAll('input:not([type=hidden]), select')).some(
                input => input.type === 'checkbox' ? input.checked : input.value && !input.name.endsWith('-price_currency')
            )) {
            spares.push(card);
            card.hidden = true;
        }
    });
    add.hidden = !spares.length && Number(total.value) >= max;
    add.onclick = () => {
        let card = spares.shift();
        if (card) {
            card.hidden = false;
        } else {
            const index = Number(total.value);
            records.insertAdjacentHTML('beforeend', root.querySelector('template').innerHTML.replaceAll('__prefix__', index));
            total.value = index + 1;
            card = records.lastElementChild;
            setup(card, index);
        }
        card.querySelector('summary').focus();
        add.hidden = !spares.length && Number(total.value) >= max;
    };
})();
