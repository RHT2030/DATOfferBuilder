const dialog = document.querySelector('dialog');
document.querySelectorAll('[data-preview]').forEach(button => {
  button.addEventListener('click', () => dialog.showModal());
});
dialog?.addEventListener('click', event => {
  if (event.target === dialog) dialog.close();
});

const ticket = document.querySelector('.stub');
if (ticket) {
  let max = 1500;
  const output = ticket.querySelector('output');
  const copy = ticket.querySelector('[data-copy]');
  const label = copy.innerHTML;
  let timer;
  ticket.querySelectorAll('[data-delta]').forEach(button => {
    button.addEventListener('click', () => {
      max += Number(button.dataset.delta);
      output.textContent = '$' + max.toLocaleString('en-US');
      ticket.querySelector('[data-delta="-100"]').disabled = max <= 100;
      ticket.querySelector('[data-delta="100"]').disabled = max >= 9900;
      copy.innerHTML = label;
    });
  });
  copy.setAttribute('aria-live', 'polite');
  copy.addEventListener('click', async () => {
    const offer = [
      'Load Offer :', 'PU: Ashville, OH - Monday @8AM to 2PM',
      'DEL: Charlotte, NC - Tuesday @8AM', 'Weight: 10,000 lb',
      'Commodity: General Freight', 'DH: 17 miles', 'Loaded Miles : 420',
      'Total Miles : 437', 'Rate : $1400 - Max Rate is $' + max
    ].join('\n');
    try {
      await navigator.clipboard.writeText(offer);
      copy.textContent = 'Copied!';
    } catch {
      window.prompt('Select and copy the sample offer', offer);
    }
    clearTimeout(timer);
    timer = setTimeout(() => { copy.innerHTML = label; }, 1800);
  });
}
