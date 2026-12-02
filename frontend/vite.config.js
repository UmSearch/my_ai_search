import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";


export default defineConfig(({ mode, command }) => ({

  plugins: [
    react(),
    ...(mode === "demo" && command === "build" ? [{
      name: "demo-network-isolation",
      transformIndexHtml: () => [{ tag: "meta", attrs: { "http-equiv": "Content-Security-Policy", content: "default-src 'self'; connect-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; object-src 'none'; base-uri 'self'; form-action 'none'" }, injectTo: "head-prepend" }],
    }] : []),
  ],


  server: {

    host: "0.0.0.0",

    port: 5173,

    strictPort: true,


    proxy: mode === "demo" ? {} : {

      "/api": {

        target: "http://127.0.0.1:8080",

        changeOrigin: true,

      },

    },

  },

}));


