window.Workshop = {
  async copy(text, output, status) {
    status.textContent = '';
    let copied = false;
    if (navigator.clipboard?.writeText) {
      try {
        await navigator.clipboard.writeText(text);
        copied = true;
      } catch {
        // The page may not have permission to write to the clipboard.
      }
    }
    if ((output.value ?? output.textContent) !== text) return;
    if (copied) {
      status.textContent = 'Copied to clipboard.';
      return;
    }
    output.focus();
    if (output instanceof HTMLTextAreaElement) output.select();
    else window.getSelection().selectAllChildren(output);
    status.textContent = 'Automatic copy is unavailable. Use your browser’s Copy command on the selection.';
  },

  download(text, filename, mime) {
    const url = URL.createObjectURL(new Blob([text], { type: `${mime};charset=utf-8` }));
    const link = document.createElement('a');
    link.href = url;
    link.download = filename;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
};
