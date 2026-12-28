const fs=require('node:fs'),assert=require('node:assert/strict');
const source=fs.readFileSync(__dirname+'/index.html','utf8').split('<script>')[1].split('</script>')[0];
const nodes={},document={getElementById(k){return nodes[k]??={add(){}}}};
class Option{}
eval(source+`
assert.match(el("answer").textContent,/1 → 2 units.*50 \\/ 62 to 46 \\/ 62/);
let count=0;
for(const key in data){
const fields=key.split('-');
['task','seed','owner','rule','share'].forEach((id,j)=>el(id).value=fields[j]);
render();
assert(!/NaN|undefined/.test(el("ledger").innerHTML+el("detail").innerHTML+el("answer").textContent));
count++;
}
assert.equal(count,3456);
console.log(count,"views verified")
`);
