import { copyFileSync } from 'node:fs';
copyFileSync(new URL('../dist/index.html', import.meta.url), new URL('../../index.html', import.meta.url));
console.log('copied dist/index.html -> ../index.html');
