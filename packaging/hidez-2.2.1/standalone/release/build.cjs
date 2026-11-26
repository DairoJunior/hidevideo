'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { createHash } = require('node:crypto');
const { execFileSync } = require('node:child_process');
const { releaseConfig, stageProduct, verifyPayload, packedFiles } = require('./staging.cjs');
const {verifyCompleteEngine,binaryTarget}=require('./native-engine-package.cjs');
const resources = path.join(__dirname, 'resources');
const env = process.env;

function required(key) {
  assert.ok(env[key]?.trim(), 'Configure ' + key + ' para este canal.');
  return env[key].trim();
}

function checkApp(appPath, team) {
  execFileSync('codesign', ['--verify', '--deep', '--strict', appPath], { stdio: 'inherit' });
  if (team) {
    execFileSync('codesign', ['--verify', '-R', 'anchor apple generic and certificate leaf[subject.OU] = "' + team + '"', appPath]);
  }
}

async function digest(file) {
  const hash = createHash('sha256');
  for await (const chunk of fs.createReadStream(file)) hash.update(chunk);
  return hash.digest('hex');
}

function notarize(file, profile) {
  const submission = JSON.parse(execFileSync('xcrun', ['notarytool', 'submit', file, '--keychain-profile', profile, '--wait', '--output-format', 'json'], { encoding: 'utf8' }));
  assert.equal(submission.status, 'Accepted', 'Notarização ' + submission.id + ': ' + submission.status);
}

function staple(file) {
  execFileSync('xcrun', ['stapler', 'staple', file], { stdio: 'inherit' });
  execFileSync('xcrun', ['stapler', 'validate', file], { stdio: 'inherit' });
}

async function main(mode, channel, requestedArch) {
  const config = releaseConfig(mode, channel, env.HIDEZ_SERVICE_ORIGIN);
  const preview = mode === 'preview';
  const windows = channel === 'windows';
  const mas = channel === 'mas';
  assert.ok(!mas || !preview, 'A versão MAS exige identidade Apple Distribution e perfil.');
  assert.ok(windows || process.platform === 'darwin', 'Use macOS para este pacote.');
  assert.ok(!windows || preview || process.platform === 'win32', 'Assine a edição Windows em um host Windows.');
  const arch = requestedArch || (windows ? 'x64' : process.arch);
  assert.ok((windows ? ['x64', 'arm64'] : ['x64', 'arm64', 'universal']).includes(arch), 'Arquitetura incompatível.');
  const name = preview ? 'HIDE-Z Preview' : 'HIDE-Z';
  const id = preview ? 'app.hidez.preview' : required('HIDEZ_APP_ID');
  assert.match(id, /^(?:[a-zA-Z][a-zA-Z0-9-]*\.)+[a-zA-Z][a-zA-Z0-9-]*$/, 'Identificador de aplicativo inválido.');
  const team = !windows && !preview ? required('HIDEZ_APPLE_TEAM_ID') : null;
  if (team) assert.match(team, /^[A-Z0-9]{10}$/);
  const profile = mas ? fs.realpathSync(required('HIDEZ_MAS_PROFILE')) : null;
  const buildNumber = mas ? required('HIDEZ_BUILD_NUMBER') : null;
  if (buildNumber) assert.match(buildNumber, /^[1-9]\d{0,3}(?:\.\d{1,2}){0,2}$/);
  const notaryProfile = channel === 'direct' && !preview ? required('HIDEZ_NOTARY_PROFILE') : null;
  const thumbprint = windows && !preview ? required('HIDEZ_WINDOWS_CERT_SHA1') : null;
  if (thumbprint) assert.match(thumbprint, /^[0-9a-f]{40}$/i);
  const publisher = preview ? 'HIDE-Z' : required('HIDEZ_PUBLISHER');
  const product = path.resolve(__dirname, '../product');
  assert.ok(!mas,'A integração dos motores completos deve ser validada no sandbox antes de gerar uma edição para a loja.');
  assert.notEqual(arch,'universal','Gere separadamente arm64 e x64: cada pacote contém seu próprio motor Python.');
  const target={platform:windows?'win32':'darwin',arch};
  const engineRoot=path.resolve(env.HIDEZ_ENGINE_ROOT||path.join(__dirname,'native-engines',target.platform+'-'+arch));
  const modelManifest=JSON.parse(fs.readFileSync(path.resolve(__dirname,'../image-engine/modelos-desabilitados/manifesto.json'),'utf8'));
  assert.deepEqual(modelManifest.features,{hide_image_1:{enabled:true},hide_image_2:{enabled:true}},'Habilite os dois motores no manifesto antes de empacotar.');
  console.log('Verificando o motor e os oito modelos para '+target.platform+'-'+arch+'…');
  await verifyCompleteEngine(engineRoot,target,modelManifest.models);
  config.nativeImage=true;
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'hide-z-build-'));
  let resultDirectory;
  try {
    const stage = path.join(temp, 'app');
    fs.mkdirSync(stage);
    const mediaTarget = channel === 'direct' ? 'darwin-'+arch :
      windows && arch === 'x64' ? 'windows-x64' : null;
    const nativeMedia = path.join(temp, 'media-tools');
    if (mediaTarget) {
      execFileSync(env.HIDEZ_BUILD_PYTHON || (process.platform === 'win32' ? 'python' : 'python3'),
        [path.join(__dirname,'prepare-media.py'), mediaTarget, nativeMedia], {stdio:'inherit'});
      config.nativeMedia = true;
      for(const tool of ['ffmpeg','ffprobe'])assert.deepEqual(binaryTarget(path.join(nativeMedia,'bin',tool+(windows?'.exe':''))),target,'Ferramenta de vídeo incompatível.');
    }
    stageProduct(product, stage, config, publisher, name);
    console.log('Interface e ferramentas de vídeo preparadas. Carregando o empacotador…');
    // Keep signing away from Finder/iCloud extended attributes attached to workspace bundles.
    const out = path.join(temp, 'out');
    let windowsExecutable;
    const { build, Platform, Arch } = require('electron-builder');
    console.log('Empacotando o aplicativo completo…');
    const macEntitlements = path.join(resources, 'entitlements.mac.plist');
    const paths = await build({
      projectDir: stage,
      publish: 'never',
      targets: (windows ? Platform.WINDOWS : Platform.MAC).createTarget(windows ? 'nsis' : mas ? 'mas' : 'dmg', Arch[arch]),
      config: {
        appId: id, productName: name, copyright: 'Copyright © ' + publisher,
        directories: { output: out, buildResources: resources },
        artifactName: 'HIDE-Z-' + (preview ? 'Preview-' : '') + '${version}-' + channel + '-${arch}.${ext}',
        electronVersion: require('./package.json').devDependencies.electron,
        ...(env.HIDEZ_ELECTRON_ZIP ? {electronDist:env.HIDEZ_ELECTRON_ZIP} : {}),
        files: [...packedFiles], asar: true, npmRebuild: false, forceCodeSigning: !preview, publish: null,
        extraResources: [
          ...(mediaTarget ? [{from:nativeMedia,to:'media-tools'}] : []),
          {from:path.join(engineRoot,'image-engine'),to:'image-engine'}
        ],
        electronFuses: {
          runAsNode: false, enableNodeOptionsEnvironmentVariable: false, enableNodeCliInspectArguments: false,
          enableEmbeddedAsarIntegrityValidation: true, onlyLoadAppFromAsar: true
        },
        mac: {
          category: 'public.app-category.video', type: 'distribution', icon: path.join(resources, 'icon.png'),
          identity: preview ? '-' : team, hardenedRuntime: !preview && !mas, notarize: false,
          entitlements: macEntitlements, entitlementsInherit: macEntitlements
        },
        mas: {
          type: 'distribution', identity: team, provisioningProfile: profile,
          bundleVersion: buildNumber, hardenedRuntime: false,
          entitlements: path.join(resources, 'entitlements.mas.plist'),
          entitlementsInherit: path.join(resources, 'entitlements.mas.inherit.plist')
        },
        dmg: { sign: !preview, title: name },
        win: {
          icon: path.join(resources, 'icon.png'), signExecutable: !preview,
          signtoolOptions: thumbprint ? { certificateSha1: thumbprint, signingHashAlgorithms: ['sha256'] } : undefined
        },
        nsis: { oneClick: false, perMachine: false, allowElevation: false, allowToChangeInstallationDirectory: true, runAfterFinish: false },
        afterPack: async ({appOutDir}) => {
          const macResources = path.join(appOutDir, name + '.app', 'Contents', 'Resources');
          if (windows) windowsExecutable = path.join(appOutDir, name + '.exe');
          const res = windows ? path.join(appOutDir, 'resources') : macResources;
          await verifyPayload(path.join(res, 'app.asar'), stage);
          await verifyCompleteEngine(res,target,modelManifest.models);
          if (mediaTarget) {
            for (const tool of ['ffmpeg','ffprobe']) {
              const relative = path.join('bin',tool+(windows ? '.exe' : ''));
              assert.equal(await digest(path.join(res,'media-tools',relative)),await digest(path.join(nativeMedia,relative)),
                'Binário nativo alterado na montagem: '+tool);
            }
          }
          for (const file of ['LICENSE.electron.txt', 'LICENSES.chromium.html']) {
            assert.ok(fs.statSync(path.join(windows ? appOutDir : res, file)).size > 1000, 'Aviso de licença ausente: ' + file);
          }
        },
        afterSign: async ({appOutDir}) => {
          if (windows) return;
          const app = path.join(appOutDir, name + '.app');
          checkApp(app, team);
          if (notaryProfile) {
            const zip = path.join(temp, 'notarization.zip');
            execFileSync('ditto', ['-c', '-k', '--sequesterRsrc', '--keepParent', app, zip]);
            notarize(zip, notaryProfile);
            staple(app);
            execFileSync('spctl', ['-a', '-t', 'execute', '-vv', app], { stdio: 'inherit' });
          }
        }
      }
    });
    const ext = windows ? '.exe' : mas ? '.pkg' : '.dmg';
    const installers = paths.filter(file => path.extname(file).toLowerCase() === ext);
    assert.equal(installers.length, 1, 'Instalador final ausente ou ambíguo.');
    const installer = installers[0];
    assert.ok(fs.statSync(installer).size>1_000_000_000,'O instalador completo precisa ter mais de 1 GB.');
    if (notaryProfile) {
      notarize(installer, notaryProfile);
      staple(installer);
      execFileSync('spctl', ['-a', '-t', 'open', '--context', 'context:primary-signature', '-vv', installer], { stdio: 'inherit' });
    }
    if (mas) execFileSync('pkgutil', ['--check-signature', installer], { stdio: 'inherit' });
    if (thumbprint) {
      for (const exe of [windowsExecutable, installer]) {
        execFileSync('signtool.exe', ['verify', '/pa', '/all', '/tw', exe], { stdio: 'inherit' });
      }
    }
    const hash = createHash('sha256');
    for await (const chunk of fs.createReadStream(installer)) hash.update(chunk);
    const parent = path.join(__dirname, 'dist', mode);
    fs.mkdirSync(parent, { recursive: true });
    resultDirectory = fs.mkdtempSync(path.join(parent, channel + '-' + arch + '-'));
    const result = path.join(resultDirectory, path.basename(installer));
    fs.copyFileSync(installer, result, fs.constants.COPYFILE_EXCL);
    fs.writeFileSync(result + '.sha256', hash.digest('hex') + '  ' + path.basename(result) + '\n');
    console.log(result);
  } catch (error) {
    if (resultDirectory) fs.rmSync(resultDirectory, { recursive: true, force: true });
    throw error;
  } finally {
    fs.rmSync(temp, { recursive: true, force: true });
  }
}

if (require.main === module) main(...process.argv.slice(2)).catch(error => { console.error(error.message); process.exitCode = 1; process.once('exit', () => { process.exitCode = 1; }); });
