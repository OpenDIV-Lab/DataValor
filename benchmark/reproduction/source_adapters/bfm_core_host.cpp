#include "BFM-VM.h"
#include <sstream>
int main(){
 double budget;
 while(cin>>node_num>>budget){
  if(node_num<1||node_num>12)return 3;
  contrast_cost.assign(node_num,0);for(auto &v:contrast_cost)cin>>v;
  oracle_values.assign(1U<<node_num,0);for(auto &v:oracle_values)cin>>v;
  if(!cin)return 4;
  std::ostringstream muted;auto* output=cout.rdbuf(muted.rdbuf());
  Result result=BFM_VM(budget,0.01);cout.rdbuf(output);
  cout<<setprecision(17)<<"{\"value\":"<<result.value<<",\"cost\":"<<result.cost<<",\"payment\":"<<result.payment<<",\"selected\":[";
  for(size_t i=0;i<captured_selection.size();i++){if(i)cout<<",";cout<<captured_selection[i];}
  cout<<"],\"payments\":[";
  for(size_t i=0;i<captured_selection.size();i++){if(i)cout<<",";cout<<captured_payments[captured_selection[i]];}
  cout<<"]}"<<endl;
 }
}
