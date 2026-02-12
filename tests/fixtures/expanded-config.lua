return {
  ensure_installed = {
    "basedpyright",
    "ruby_lsp",
    "jdtls",
    "vtsls",
    "zls",
    "html_ls",
    "cssls"
  },
  servers = {
    basedpyright = {
      settings = {
        basedpyright = {
          analysis = { typeCheckingMode = "standard" }
        }
      }
    }
  }
}
