import '@testing-library/jest-dom';

// Polyfill URL.createObjectURL and revokeObjectURL in jsdom
if (typeof window !== 'undefined') {
  window.URL.createObjectURL = () => 'blob:mock-url';
  window.URL.revokeObjectURL = () => {};
}

