// From the repository root, with Inkscape and ImageMagick 6 installed: node tools/icons.mjs
import {execFileSync as run} from 'node:child_process'
import {mkdtempSync, writeFileSync, readFileSync, copyFileSync, rmSync} from 'node:fs'
import {tmpdir} from 'node:os'
import {join} from 'node:path'

const folder = 'edizioni/omni/'
const tmp = mkdtempSync(join(tmpdir(), 'omni-icons-'))
const sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256]
const png = size => join(tmp, size + '.png')
try {
  const svg = readFileSync(folder + 'radar.svg', 'utf8')
  // Simplify the arc and strengthen the sweep at taskbar sizes.
  const small = join(tmp, 'small.svg')
  writeFileSync(small, svg.replace(/<path d="M74[^>]+>/, '')
    .replace('width="12"', 'width="18"').replace('width="17"', 'width="23"')
    .replaceAll('r="15"', 'r="19"'))
  for (const size of sizes) {
    run('inkscape', [size <= 20 ? small : folder + 'radar.svg', '-w', String(size), '-o', png(size)])
  }
  copyFileSync(png(128), folder + 'logo.png')
  copyFileSync(png(256), folder + 'anteprima-256.png')
  run('convert', [...sizes.map(png), folder + 'app.ico'])
  for (const scale of [1, 2]) {
    const suffix = scale === 1 ? '.bmp' : '@2x.bmp'
    const bitmap = (name, args) => run('convert', [...args, '-alpha', 'off', '-type', 'TrueColor',
      '-depth', '8', 'BMP3:' + folder + name + suffix])
    bitmap('wizard-small', [png(128), '-resize', String(48*scale), '-background', 'white',
      '-gravity', 'center', '-extent', 55*scale+'x'+55*scale, '-alpha', 'remove'])
    const label = (font, size, offset, color, text) => ['-font', 'frontend/assets/fonts/'+font+'.ttf',
      '-pointsize', String(size*scale), '-fill', color, '-annotate', '+0+'+offset*scale, text]
    bitmap('wizard', ['-size', 164*scale+'x'+314*scale, 'xc:#101618', '-gravity', 'North',
      '(', png(256), '-resize', String(96*scale), ')', '-geometry', '+0+'+68*scale, '-composite',
      ...label('Poppins-SemiBold', 17, 180, '#f0f6f6', 'Omni-Scanner'),
      ...label('JetBrainsMono-Medium', 11, 209, '#56d5c9', 'Modbus · BACnet'),
      ...label('Poppins-Regular', 10, 282, '#b3c2c6', 'Catalin Dodu')])
  }
} finally {
  rmSync(tmp, {recursive:true, force:true})
}
