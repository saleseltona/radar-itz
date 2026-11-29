# CSS do painel (Tailwind compilado)

O painel usa `static/radar_tailwind.css`, gerado a partir das classes de
`static/stitch_dashboard.html`, `static/*.js` e `src/web_server.py`. O arquivo fica
no repositório: o Render não roda build de CSS.

Depois de usar uma classe Tailwind nova, gere o CSS de novo (na raiz do repositório):

```
npx tailwindcss@3.4.17 -c tools/tailwind/tailwind.config.js -i tools/tailwind/input.css -o static/radar_tailwind.css --minify
```

e aumente o `?v=` do `<link>` em `static/stitch_dashboard.html`. O tema (cores,
fontes, tamanhos) está em `tailwind.config.js`.
