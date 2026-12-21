// =============================================================================
// ADMIN LOGIN — email/password, then verify the account is a real admin.
// A successful Supabase login is NOT enough: we call the backend /admin/me with
// the session token, and the backend checks the server-only public.admins table.
// Non-admins are signed out immediately so a student session can't reach here.
// =============================================================================

document.addEventListener('DOMContentLoaded', () => {
  const client = window.supabase;
  if (!client) { alert('Supabase not initialised. Check js/config.js.'); return; }

  const form      = document.getElementById('adminForm');
  const emailEl   = document.getElementById('email');
  const passEl    = document.getElementById('password');
  const errorBox  = document.getElementById('loginError');
  const loader    = document.getElementById('loader');
  const submitBtn = document.getElementById('submitBtn');

  const showError = (m) => { errorBox.textContent = m; errorBox.classList.remove('d-none'); };
  const clearError = () => errorBox.classList.add('d-none');
  const busy = (on) => { loader.style.display = on ? 'block' : 'none'; submitBtn.disabled = on; };

  const forgot = document.getElementById('forgotPassword');
  const repeat = document.getElementById('confirmPassword');
  const status = document.getElementById('loginStatus');
  const recovery = new URLSearchParams(location.search).has('recovery');
  const inform = message => {
    status.hidden = !message;
    status.textContent = message;
  };

  if (recovery) {
    document.querySelector('h1').textContent = 'Reset admin password';
    emailEl.parentElement.hidden = true;
    emailEl.disabled = true;
    passEl.previousElementSibling.textContent = 'New password';
    passEl.autocomplete = 'new-password';
    passEl.minLength = 8;
    repeat.required = true;
    document.getElementById('confirmGroup').hidden = false;
    submitBtn.textContent = 'Save new password';
    forgot.textContent = 'Back to login';
    forgot.onclick = () => location.replace('/admin-login.html');
    submitBtn.disabled = true;
    inform('Checking the recovery link…');
    verifyAdmin().then(ok => {
      submitBtn.disabled = !ok;
      inform(ok ? '' : 'The recovery link is invalid or expired. Request another link from Admin Login.');
    });
  } else {
    verifyAdmin().then(ok => { if (ok) location.replace('/admin.html'); });
    forgot.onclick = async () => {
      clearError();
      if (!emailEl.reportValidity()) return;
      forgot.disabled = true;
      busy(true);
      try {
        const { error } = await client.auth.resetPasswordForEmail(emailEl.value.trim(), {
          redirectTo: location.origin + '/admin-login.html?recovery=1'
        });
        if (error) throw error;
        inform('Check your email for a password reset link.');
      } catch (err) {
        showError(err.message || 'Could not request a recovery email.');
      } finally {
        forgot.disabled = false;
        busy(false);
      }
    };
  }

  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    clearError();
    inform('');
    if (recovery) {
      if (passEl.value !== repeat.value) return showError('The two passwords must match.');
      busy(true);
      try {
        if (!await verifyAdmin()) throw Error('Request another recovery link from Admin Login.');
        const { error } = await client.auth.updateUser({ password: passEl.value });
        if (error) throw error;
        form.reset();
        location.replace('/admin.html');
      } catch (err) {
        showError(err.message || 'Password change failed.');
        busy(false);
      }
      return;
    }
    busy(true);
    try {
      const { error } = await client.auth.signInWithPassword({
        email: (emailEl.value || '').trim(),
        password: passEl.value || ''
      });
      if (error) throw error;

      const ok = await verifyAdmin();
      if (ok) {
        window.location.href = '/admin.html';
      } else {
        await client.auth.signOut();          // don't leave a non-admin session around
        busy(false);
        showError('This account is not an admin.');
      }
    } catch (err) {
      busy(false);
      showError(err.message || 'Login failed.');
    }
  });
});

// Returns true only if there's a session AND the backend confirms admin rights.
async function verifyAdmin() {
  try {
    const { data: { session } } = await window.supabase.auth.getSession();
    if (!session) return false;
    const res = await fetch(`${API_BASE_URL}/admin/me`, {
      headers: { 'Authorization': 'Bearer ' + session.access_token }
    });
    return res.ok;
  } catch (e) {
    console.error('[AdminLogin] verify failed:', e.message);
    return false;
  }
}
