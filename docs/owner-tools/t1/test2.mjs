export default {
  async fetch(request, env) {
    return new Response("v2 | secret " + (env.DUMMY ? "present" : "MISSING") + " | plain=" + env.PLAIN + " | d1 " + (env.DB ? "bound" : "MISSING") + "\n");
  },
  async scheduled() {}
};
