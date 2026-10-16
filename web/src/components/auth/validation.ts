export const emailError = (email: string) => /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim()) ? '' : 'Введите корректный email.'
export const passwordError = (password: string) => Array.from(password).length < 6 || new TextEncoder().encode(password).length > 72 ? 'Пароль: минимум 6 символов, максимум 72 байта UTF-8.' : ''
export const codeError = (code: string) => /^\d{6}$/.test(code) ? '' : 'Введите код из 6 цифр.'
export type AuthView = 'login' | 'register' | 'reset'
