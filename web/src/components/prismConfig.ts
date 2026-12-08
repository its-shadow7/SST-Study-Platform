import { PrismLight as SyntaxHighlighter } from 'react-syntax-highlighter';
import { vscDarkPlus } from 'react-syntax-highlighter/dist/esm/styles/prism';
import bash from 'react-syntax-highlighter/dist/esm/languages/prism/bash';
import c from 'react-syntax-highlighter/dist/esm/languages/prism/c';
import cpp from 'react-syntax-highlighter/dist/esm/languages/prism/cpp';
import css from 'react-syntax-highlighter/dist/esm/languages/prism/css';
import http from 'react-syntax-highlighter/dist/esm/languages/prism/http';
import java from 'react-syntax-highlighter/dist/esm/languages/prism/java';
import javascript from 'react-syntax-highlighter/dist/esm/languages/prism/javascript';
import json from 'react-syntax-highlighter/dist/esm/languages/prism/json';
import jsx from 'react-syntax-highlighter/dist/esm/languages/prism/jsx';
import markdown from 'react-syntax-highlighter/dist/esm/languages/prism/markdown';
import markup from 'react-syntax-highlighter/dist/esm/languages/prism/markup';
import powershell from 'react-syntax-highlighter/dist/esm/languages/prism/powershell';
import python from 'react-syntax-highlighter/dist/esm/languages/prism/python';
import sql from 'react-syntax-highlighter/dist/esm/languages/prism/sql';
import tsx from 'react-syntax-highlighter/dist/esm/languages/prism/tsx';
import typescript from 'react-syntax-highlighter/dist/esm/languages/prism/typescript';
import yaml from 'react-syntax-highlighter/dist/esm/languages/prism/yaml';

const LANGUAGES: Record<string, any> = {
  bash,
  c,
  cpp,
  css,
  http,
  java,
  javascript,
  json,
  jsx,
  markdown,
  markup,
  powershell,
  python,
  sql,
  tsx,
  typescript,
  yaml,
};

Object.entries(LANGUAGES).forEach(([name, grammar]) => {
  SyntaxHighlighter.registerLanguage(name, grammar);
});

const ALIAS_MAP: Record<string, string[]> = {
  bash: ['sh', 'shell'],
  cpp: ['c++'],
  javascript: ['js'],
  markdown: ['md'],
  markup: ['html', 'xml'],
  powershell: ['ps1'],
  python: ['py'],
  typescript: ['ts'],
  yaml: ['yml'],
};

const registerAlias = (SyntaxHighlighter as unknown as {
  alias?: (name: string, aliases: string[]) => void;
}).alias;

if (typeof registerAlias === 'function') {
  Object.entries(ALIAS_MAP).forEach(([name, aliases]) => {
    registerAlias(name, aliases);
  });
}

export { SyntaxHighlighter, vscDarkPlus };
