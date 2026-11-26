'use strict';

function resolveProfile({packaged, platform, mas, config, devOrigin, edition}) {
  const preview=packaged && edition==='HIDE-Z Preview';
  if (packaged && (preview !== (config?.preview===true) || (config?.channel==='mas' && preview)))
    throw new Error('Perfil de instalação incompatível.');
  if (packaged && mas && platform === 'darwin' && config?.channel === 'mas' && config.serviceOrigin === null)
    return {channel:'mas', serviceOrigin:null};
  const channel = packaged ? config?.channel : 'development';
  const expected = {darwin:'direct', win32:'windows'};
  if (packaged && (mas || !expected[platform] || channel !== expected[platform]))
    throw new Error('Canal de distribuição incompatível.');
  const url = new URL(packaged ? config?.serviceOrigin : devOrigin);
  if (url.username || url.password || url.search || url.hash || url.pathname !== '/')
    throw new Error('Endereço do serviço inválido.');
  const loopback = ['127.0.0.1', 'localhost', '[::1]'].includes(url.hostname);
  if (preview && config.serviceOrigin==='http://127.0.0.1:4780') return {channel,serviceOrigin:url.origin};
  if (packaged ? url.protocol !== 'https:' || loopback : !loopback || !['http:','https:'].includes(url.protocol))
    throw new Error('Origem do serviço inválida para este canal.');
  return {channel,serviceOrigin:url.origin};
}

function createAccess(profile, request=fetch, locale='pt-BR') {
  let token;
  async function call(endpoint, method='GET', body, bearer=token) {
    const headers = {'Accept-Language':locale,Accept:'application/json','X-Hidez-Capability':'media-usage-v3'};
    if (bearer) headers.Authorization = 'Bearer '+bearer;
    if (body) headers['Content-Type']='application/json';
    let res;
    try {
      res = await request(profile.serviceOrigin+'/api/desktop/'+endpoint, {
        method, headers, body:body && JSON.stringify(body), redirect:'error', signal:AbortSignal.timeout(12000)
      });
    } catch { throw new Error('Não foi possível conectar ao serviço de contas.'); }
    if (!res.ok) {
      if (res.status === 401 && bearer === token) token = undefined;
      if ((endpoint.startsWith('usage/') && [400,403,409,413,426].includes(res.status)) ||
          (['session','access'].includes(endpoint) && [403,426].includes(res.status))) {
        const error = await res.json().catch(()=>null);
        if (typeof error?.error === 'string') throw Object.assign(new Error(error.error), {status:res.status});
      }
      throw new Error(res.status===401 ? 'Confira seu e-mail e senha e entre novamente.' : 'O serviço de contas não atendeu à solicitação.');
    }
    return res.status===204 ? {} : res.json();
  }
  async function status() {
    if (profile.channel==='mas') return {active:true,email:null};
    if (!token) return {active:false,email:null};
    const bearer=token;
    const value=await call('access','GET',undefined,bearer);
    if (bearer !== token) return {active:false,email:null};
    return {active:value.active===true,...(Array.isArray(value.resources) && {resources:value.resources}),email:typeof value.email==='string' ? value.email : null};
  }
  return {
    status,
    async login(email,password) {
      if (!profile.serviceOrigin || typeof email!=='string' || email.length>320 || typeof password!=='string' || password.length>1024)
        throw new Error('Confira os dados de acesso.');
      const result=await call('session','POST',{email,password},null);
      if (typeof result.token!=='string' || !result.token) throw new Error('Sessão inválida.');
      token=result.token;
      return status();
    },
    async authorize(feature) {
      const account=await status();
      if (!account.active) throw new Error('É necessário ter uma licença ativa para exportar.');
      if(feature && account.resources && !account.resources.includes(feature)) throw new Error('O plano não libera os recursos selecionados.');
    },
    async usage(action, data) {
      if (profile.channel === 'mas') return;
      if (!token) throw new Error('Entre na sua conta para exportar.');
      return call('usage/'+action,'POST',data);
    },
    async logout() {
      const bearer=token;
      token=undefined;
      if (bearer) await call('logout','POST',{},bearer);
    }
  };
}
module.exports={resolveProfile,createAccess};
