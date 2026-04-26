// Small shared UI helpers used by server-rendered pages.
function showToast(title, message, type = 'success') {
  const container = document.getElementById('toast-container');
  if (!container) return;

  const toast = document.createElement('div');
  const isSuccess = type === 'success';
  const bgColor = isSuccess
    ? 'bg-emerald-50 border-emerald-200 text-emerald-800'
    : 'bg-red-50 border-red-200 text-red-800';
  const icon = isSuccess
    ? '<svg class="w-5 h-5 text-emerald-500" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M5 13l4 4L19 7"/></svg>'
    : '<svg class="w-5 h-5 text-red-500" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z"/></svg>';

  toast.className = `${bgColor} border p-4 rounded-xl shadow-lg transition-all duration-300 translate-y-10 opacity-0 min-w-[300px] max-w-md`;
  toast.innerHTML = `
    <div class="flex items-start gap-3">
      <div class="mt-0.5">${icon}</div>
      <div>
        <div class="font-bold text-sm" data-toast-title></div>
        <div class="text-xs opacity-80 mt-1 whitespace-pre-line" data-toast-message></div>
      </div>
    </div>
  `;
  toast.querySelector('[data-toast-title]').textContent = title;
  toast.querySelector('[data-toast-message]').textContent = message;

  container.appendChild(toast);
  requestAnimationFrame(() => toast.classList.remove('translate-y-10', 'opacity-0'));

  setTimeout(() => {
    toast.classList.add('opacity-0', 'translate-y-2');
    setTimeout(() => toast.remove(), 300);
  }, 8000);
}
