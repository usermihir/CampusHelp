import React, { useState, useEffect, useRef } from 'react';
import { Mail, Compass, Eye, EyeOff, Lock } from 'lucide-react';
import api from '../services/api';
import './Auth.css';

// ── OTP flow is preserved below but not shown in the UI (bypassed for demos).
// To re-enable: wire Sign Up button to handleRequestOTP and restore otp/set-password steps.
// const RESEND_COOLDOWN = 60;

const Auth = ({ onAuthSuccess }) => {
    // step: 'email' | 'login' | 'signup'
    const [step, setStep] = useState('email');

    const [email, setEmail] = useState('');
    const [password, setPassword] = useState('');
    const [confirmPassword, setConfirmPassword] = useState('');

    const [loading, setLoading] = useState(false);
    const [error, setError] = useState('');
    const [message, setMessage] = useState('');

    const [showPassword, setShowPassword] = useState(false);
    const [showConfirmPassword, setShowConfirmPassword] = useState(false);

    const clearMessages = () => { setError(''); setMessage(''); };
    const normalizeEmail = (raw) => raw.trim().toLowerCase();
    const isKgpEmail = (e) => e.split('@').pop() === 'kgpian.iitkgp.ac.in';

    const saveTokens = ({ access_token, refresh_token }) => {
        localStorage.setItem('kgp_auth_token', access_token);
        if (refresh_token) localStorage.setItem('kgp_refresh_token', refresh_token);
    };

    const validateEmail = () => {
        const norm = normalizeEmail(email);
        if (!isKgpEmail(norm)) {
            setError('Only @kgpian.iitkgp.ac.in email addresses are allowed.');
            return null;
        }
        return norm;
    };

    // ── email → login step ───────────────────────────────────────
    const handleGoToLogin = (e) => {
        e.preventDefault();
        clearMessages();
        const norm = validateEmail();
        if (!norm) return;
        setEmail(norm);
        setPassword('');
        setShowPassword(false);
        setStep('login');
    };

    // ── email → signup step ──────────────────────────────────────
    const handleGoToSignup = () => {
        clearMessages();
        const norm = validateEmail();
        if (!norm) return;
        setEmail(norm);
        setPassword('');
        setConfirmPassword('');
        setShowPassword(false);
        setShowConfirmPassword(false);
        setStep('signup');
    };

    // ── Login ────────────────────────────────────────────────────
    const handleLogin = async (e) => {
        e.preventDefault();
        setLoading(true);
        clearMessages();
        try {
            const res = await api.post('/auth/login', { email, password });
            saveTokens(res.data);
            onAuthSuccess(res.data.access_token);
        } catch (err) {
            setError(err.response?.data?.detail || 'Sign in failed. Please check your credentials.');
        } finally {
            setLoading(false);
        }
    };

    // ── Signup (direct — no OTP) ─────────────────────────────────
    const handleSignup = async (e) => {
        e.preventDefault();
        clearMessages();
        if (password !== confirmPassword) { setError('Passwords do not match.'); return; }
        if (password.length < 8) { setError('Password must be at least 8 characters.'); return; }
        setLoading(true);
        try {
            const res = await api.post('/auth/signup', { email, password });
            saveTokens(res.data);
            onAuthSuccess(res.data.access_token);
        } catch (err) {
            setError(err.response?.data?.detail || 'Sign up failed. Please try again.');
        } finally {
            setLoading(false);
        }
    };

    // ── OTP helpers (preserved, not shown in UI) ─────────────────
    // handleRequestOTP / handleVerifyOTP / handleSetPassword / handleResend
    // are intentionally removed from the active UI.
    // They can be restored by re-wiring the Sign Up button to handleRequestOTP.

    // ── Step indicator ───────────────────────────────────────────
    const dot1Class = step === 'email' ? 'active' : 'done';
    const dot2Class = (step === 'login' || step === 'signup') ? 'active' : '';

    const headerMap = {
        email:  { title: 'Welcome to CampusHelp', sub: 'Sign in or create an account' },
        login:  { title: 'Welcome back',           sub: 'Enter your password' },
        signup: { title: 'Create an account',      sub: 'Choose a secure password' },
    };
    const { title, sub } = headerMap[step];

    return (
        <div className="vintage-auth-wrapper">
            <div className="vintage-auth-container">

                <div className="auth-illustration-side desktop-only">
                    <img src="/vintage-illustration.jpg" alt="Vintage Campus" className="vintage-illustration" />
                    <div className="illustration-overlay"></div>
                </div>

                <div className="auth-form-side">
                    <div className="auth-form-content">

                        <div className="auth-brand"><Compass size={32} /></div>

                        <div className="auth-step-indicator">
                            <div className={`auth-step-dot ${dot1Class}`} />
                            <div className={`auth-step-dot ${dot2Class}`} />
                        </div>

                        <div className="auth-header">
                            <h2>{title}</h2>
                            <p className="auth-subtitle">&ldquo;{sub}&rdquo;</p>
                        </div>

                        <div className="ornamental-divider" style={{ marginBottom: '2.5rem' }}></div>

                        {message && (
                            <div style={{ marginBottom: '1.5rem', color: '#2e7d32', fontSize: '0.9rem', padding: '1rem', backgroundColor: '#e8f5e9', borderRadius: '2px', borderLeft: '4px solid #4caf50' }}>
                                {message}
                            </div>
                        )}
                        {error && (
                            <div style={{ marginBottom: '1.5rem', color: '#c62828', fontSize: '0.9rem', padding: '1rem', backgroundColor: '#ffebee', borderRadius: '2px', borderLeft: '4px solid #ef5350' }}>
                                {error}
                            </div>
                        )}

                        {/* ── STEP: email ── */}
                        {step === 'email' && (
                            <form className="vintage-form" onSubmit={handleGoToLogin}>
                                <div className="form-group">
                                    <label>KGPian Email Address</label>
                                    <div className="input-wrapper">
                                        <Mail size={18} className="input-icon" />
                                        <input
                                            type="email"
                                            placeholder="student@kgpian.iitkgp.ac.in"
                                            value={email}
                                            onChange={e => setEmail(e.target.value)}
                                            required
                                            autoFocus
                                        />
                                    </div>
                                </div>
                                <button type="submit" className="vintage-btn-primary" disabled={loading}>
                                    Sign In
                                </button>
                                <button
                                    type="button"
                                    className="vintage-btn-primary"
                                    style={{ marginTop: '0.75rem', background: 'transparent', border: '1px solid #bfa58a', color: '#6d4c41', opacity: 0.9 }}
                                    disabled={loading}
                                    onClick={handleGoToSignup}
                                >
                                    Sign Up
                                </button>
                            </form>
                        )}

                        {/* ── STEP: login ── */}
                        {step === 'login' && (
                            <form className="vintage-form" onSubmit={handleLogin}>
                                <div className="form-group">
                                    <label>Password</label>
                                    <div className="input-wrapper">
                                        <Lock size={18} className="input-icon" />
                                        <input
                                            type={showPassword ? 'text' : 'password'}
                                            placeholder="Enter your password"
                                            value={password}
                                            onChange={e => setPassword(e.target.value)}
                                            required
                                            autoFocus
                                        />
                                        <button type="button" className="password-toggle" onClick={() => setShowPassword(v => !v)} tabIndex={-1}>
                                            {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
                                        </button>
                                    </div>
                                </div>
                                <button type="submit" className="vintage-btn-primary" disabled={loading}>
                                    {loading ? 'Signing in…' : 'Sign In'}
                                </button>
                                <div className="form-options" style={{ marginTop: '1rem', justifyContent: 'center' }}>
                                    <button type="button" className="forgot-password"
                                        style={{ background: 'none', border: 'none', cursor: 'pointer' }}
                                        onClick={() => { setStep('email'); setPassword(''); clearMessages(); }}>
                                        ← Back
                                    </button>
                                </div>
                            </form>
                        )}

                        {/* ── STEP: signup ── */}
                        {step === 'signup' && (
                            <form className="vintage-form" onSubmit={handleSignup}>
                                <div className="form-group">
                                    <label>Password</label>
                                    <div className="input-wrapper">
                                        <Lock size={18} className="input-icon" />
                                        <input
                                            type={showPassword ? 'text' : 'password'}
                                            placeholder="Min. 8 characters"
                                            value={password}
                                            onChange={e => setPassword(e.target.value)}
                                            required
                                            autoFocus
                                            minLength={8}
                                        />
                                        <button type="button" className="password-toggle" onClick={() => setShowPassword(v => !v)} tabIndex={-1}>
                                            {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
                                        </button>
                                    </div>
                                </div>
                                <div className="form-group">
                                    <label>Confirm Password</label>
                                    <div className="input-wrapper">
                                        <Lock size={18} className="input-icon" />
                                        <input
                                            type={showConfirmPassword ? 'text' : 'password'}
                                            placeholder="Re-enter password"
                                            value={confirmPassword}
                                            onChange={e => setConfirmPassword(e.target.value)}
                                            required
                                            minLength={8}
                                        />
                                        <button type="button" className="password-toggle" onClick={() => setShowConfirmPassword(v => !v)} tabIndex={-1}>
                                            {showConfirmPassword ? <EyeOff size={16} /> : <Eye size={16} />}
                                        </button>
                                    </div>
                                </div>
                                <button type="submit" className="vintage-btn-primary" disabled={loading}>
                                    {loading ? 'Creating account…' : 'Create Account'}
                                </button>
                                <div className="form-options" style={{ marginTop: '1rem', justifyContent: 'center' }}>
                                    <button type="button" className="forgot-password"
                                        style={{ background: 'none', border: 'none', cursor: 'pointer' }}
                                        onClick={() => { setStep('email'); setPassword(''); setConfirmPassword(''); clearMessages(); }}>
                                        ← Back
                                    </button>
                                </div>
                            </form>
                        )}

                    </div>
                </div>
            </div>
        </div>
    );
};

export default Auth;
