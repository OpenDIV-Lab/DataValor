// DataMechBench-owned finite-oracle host. This is not the upstream
// TripleEagle implementation. It supplies only the API required by the
// unmodified BFM-VM algorithm header for a declared oracle specialization.
#ifndef DATAMECHBENCH_ORACLE_HOST
#define DATAMECHBENCH_ORACLE_HOST
#include <iostream>
#include <vector>
#include <cmath>
#include <chrono>
#include <algorithm>
#include <iomanip>
using namespace std;
inline int node_num=0;
inline vector<double> contrast_cost;
inline vector<double> oracle_values;
inline vector<int> captured_selection;
inline vector<double> captured_payments;
inline double evaluate(const vector<int>& ids) {unsigned mask=0; for(int i:ids) mask|=1U<<i; return oracle_values[mask];}
inline double f_u(int i){return oracle_values[1U<<i];}
class S_class {
 public:
 vector<int> Set,selected;
 vector<double> node_price;
 double S_cost=0,S_revenue=0,S_price=0;
 S_class():selected(node_num,0),node_price(node_num,0){}
 double marginal(int i){ if(selected[i])return 0;auto proposed=Set;proposed.push_back(i);return evaluate(proposed)-evaluate(Set);}
 void add_element_truth(double marginal,int i,double price){selected[i]=1;Set.push_back(i);node_price[i]=price;S_revenue+=marginal;S_cost+=contrast_cost[i];S_price+=price;}
 double f_S(){captured_selection=Set;captured_payments=node_price;return evaluate(Set);}
};
class Result {
 public:double value,cost,payment;int count;long long queries,nanoseconds;
 Result(double v,double c,double p,int n,long long q,long long t):value(v),cost(c),payment(p),count(n),queries(q),nanoseconds(t){}
};
#endif
