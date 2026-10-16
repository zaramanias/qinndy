// The capability stays in memory and is sent only in the existing same-origin POST.
let token=location.hash.slice(1); history.replaceState(null,'',location.pathname);
const copy={
ru:{language:'Язык',eyebrow:'ДОСТУП К АККАУНТУ',title:'Вернёмся к ясности.',description:'Придумай новый пароль, чтобы вернуться в qinndy.',password:'Новый пароль',confirmation:'Повтори новый пароль',hint:'Минимум 6 символов, максимум 72 байта UTF-8.',submit:'Сохранить пароль',loading:'Сохраняем…',successTitle:'Всё готово.',successText:'Пароль успешно изменён. Вернитесь в приложение qinndy и войдите с новым паролем',invalidTitle:'Нужна новая ссылка.',invalidText:'Ссылка уже использована или срок её действия истёк. Запросите новую',mismatch:'Пароли не совпадают. Проверь оба поля.',length:'Пароль должен содержать минимум 6 символов и не более 72 байт UTF-8.',error:'Не удалось сохранить пароль. Попробуй ещё раз.',network:'Не удалось подключиться. Проверь интернет и попробуй снова.',footer:'Больше ясности. Больше спокойствия.'},
en:{language:'Language',eyebrow:'ACCOUNT ACCESS',title:'A fresh start.',description:'Choose a new password to get back to qinndy.',password:'New password',confirmation:'Repeat new password',hint:'At least 6 characters, up to 72 UTF-8 bytes.',submit:'Save new password',loading:'Saving…',successTitle:'You’re all set.',successText:'Your password has been changed successfully. Return to the qinndy app and sign in with your new password.',invalidTitle:'Let’s get a new link.',invalidText:'This link has already been used or has expired. Please request a new one.',mismatch:'Your passwords don’t match. Check both fields.',length:'Use at least 6 characters and no more than 72 UTF-8 bytes.',error:'We couldn’t save your password. Please try again.',network:'Couldn’t connect. Check your internet connection and try again.',footer:'A little more clarity. A little more peace of mind.'},
es:{language:'Idioma',eyebrow:'ACCESO A TU CUENTA',title:'Volvamos a lo sencillo.',description:'Elige una nueva contraseña para volver a qinndy.',password:'Nueva contraseña',confirmation:'Repite la nueva contraseña',hint:'Al menos 6 caracteres y un máximo de 72 bytes UTF-8.',submit:'Guardar contraseña',loading:'Guardando…',successTitle:'Todo listo.',successText:'Tu contraseña se ha cambiado correctamente. Vuelve a la aplicación qinndy e inicia sesión con tu nueva contraseña.',invalidTitle:'Necesitas un enlace nuevo.',invalidText:'Este enlace ya se ha utilizado o ha caducado. Solicita uno nuevo.',mismatch:'Las contraseñas no coinciden. Revisa los dos campos.',length:'Usa al menos 6 caracteres y un máximo de 72 bytes UTF-8.',error:'No hemos podido guardar la contraseña. Inténtalo de nuevo.',network:'No hemos podido conectar. Comprueba tu conexión e inténtalo de nuevo.',footer:'Más claridad. Más tranquilidad.'}
};
let language=(navigator.languages||[navigator.language]).map(v=>v.toLowerCase().split('-')[0]).find(v=>copy[v])||'en';
let state='form', errorKey=null, busy=false;
const form=document.querySelector('form'), status=document.querySelector('#status');
const selector=document.querySelector('#language'), button=document.querySelector('#submit');
function translate(){
 const c=copy[language];document.documentElement.lang=language;document.title='qinndy · '+c.password;selector.value=language;selector.setAttribute('aria-label',c.language);
 document.querySelectorAll('[data-copy]').forEach(el=>{el.textContent=c[el.dataset.copy];});
 button.textContent=c[busy?'loading':'submit'];
 if(errorKey)status.textContent=c[errorKey];
 if(state!=='form'){document.querySelector('#result-title').textContent=c[state+'Title'];document.querySelector('#result-text').textContent=c[state+'Text'];}
}
function result(next){state=next;token='';form.reset();form.hidden=true;document.querySelector('.intro').hidden=true;document.querySelector('#result').hidden=false;document.querySelector('#result-icon').textContent=next==='success'?'✓':'!';translate();document.querySelector('#result-title').focus();}
function error(key){errorKey=key;status.hidden=false;translate();}
selector.addEventListener('change',()=>{language=selector.value;translate();});
translate();
if(!/^[A-Za-z0-9_-]{43}$/.test(token))result('invalid');
form.addEventListener('submit',async event=>{event.preventDefault();if(busy||state!=='form')return;
const fields=new FormData(form),password=fields.get('password');
if(Array.from(password).length<6 || new TextEncoder().encode(password).length>72){error('length');return;}
if(password!==fields.get('confirmation')){error('mismatch');return;}
busy=true;button.disabled=true;form.setAttribute('aria-busy','true');form.querySelectorAll('input').forEach(el=>el.disabled=true);status.hidden=true;errorKey=null;translate();
try{const response=await fetch(location.pathname,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({token,password,name:''})});
if(response.ok)result('success');else if(response.status===400)result('invalid');else error('error');
}catch(_){error('network');}finally{busy=false;button.disabled=false;form.removeAttribute('aria-busy');form.querySelectorAll('input').forEach(el=>el.disabled=false);translate();}});
