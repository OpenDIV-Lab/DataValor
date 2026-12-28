"""Train-only preprocessing and frozen owner games across classification/regression."""
from __future__ import annotations

import hashlib
import itertools
import time
from pathlib import Path
from typing import Any

import numpy as np
from sklearn import datasets
from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.metrics import accuracy_score, mean_squared_error
from sklearn.model_selection import train_test_split
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from .data import OwnerDataset
from .direct_market_transfer import OPENML_FILES
from .heldout_sources import build_owner_dataset_from_arff
from .market_decisions import FrozenOwnerGame


def owner_partition(y: np.ndarray, count: int, policy: str, seed: int) -> dict[str, tuple[int, ...]]:
    rng = np.random.default_rng(seed)
    order = rng.permutation(len(y))
    if policy == 'iid':
        groups = np.array_split(order, count)
    elif policy == 'quantity_skew':
        weights = np.arange(1, count+1, dtype=float)
        sizes = np.maximum(2, np.floor(len(y)*weights/weights.sum()).astype(int))
        sizes[-1] += len(y)-int(sizes.sum())
        groups = np.split(order, np.cumsum(sizes)[:-1])
    else:
        raise ValueError('unknown partition:'+policy)
    return {f'o{i}':tuple(map(int, group)) for i,group in enumerate(groups)}


def load_task(family: str, seed: int, maximum_rows: int, root: Path) -> tuple[OwnerDataset, str, str]:
    if family.startswith('openml-'):
        number = int(family.split('-')[1]);filename,target=OPENML_FILES[number]
        path=root/'benchmark/data/heldout/raw/openml'/filename
        ds=build_owner_dataset_from_arff(path,dataset_id=family,target_attribute=target,
                                        seed=seed,maximum_rows=maximum_rows)
        return ds,'classification',hashlib.sha256(path.read_bytes()).hexdigest()
    loaded = getattr(datasets,'load_'+family)()
    x=np.asarray(loaded.data);y=np.asarray(loaded.target)
    task='regression' if family=='diabetes' else 'classification'
    digest=hashlib.sha256(np.ascontiguousarray(x).tobytes()+np.ascontiguousarray(y).tobytes()).hexdigest()
    indices=np.arange(len(y))
    if len(y)>maximum_rows:
        indices,_=train_test_split(indices,train_size=maximum_rows,random_state=seed,
                                   stratify=y if task=='classification' else None)
    train_val,test=train_test_split(indices,test_size=.2,random_state=seed,
                                   stratify=y[indices] if task=='classification' else None)
    train,val=train_test_split(train_val,test_size=.25,random_state=seed,
                               stratify=y[train_val] if task=='classification' else None)
    ds=OwnerDataset(family,x.shape,train,val,test,x[train],y[train],x[val],y[val],x[test],y[test],
                    {},{},split_seed=seed,dataset_hash=digest)
    return ds,task,digest


def train_game(dataset: OwnerDataset, task: str, model_family: str, partition: str,
               count: int, trees: int) -> tuple[FrozenOwnerGame, dict[str, Any]]:
    started=time.perf_counter()
    owner_rows=owner_partition(dataset.y_train,count,partition,dataset.split_seed)
    owners=tuple(owner_rows)
    validation={};test={};fits=0
    for size in range(count+1):
        for subset in itertools.combinations(owners,size):
            rows=[r for o in subset for r in owner_rows[o]]
            if not rows or (task=='classification' and len(np.unique(dataset.y_train[rows]))<2):
                if task=='classification':
                    values,counts=np.unique(dataset.y_train,return_counts=True)
                    center=values[np.argmax(counts)]
                else:center=float(np.mean(dataset.y_train))
                predictions=[np.full(len(y),center) for y in [dataset.y_validation,dataset.y_test]]
            else:
                if model_family=='linear':
                    core=LogisticRegression(max_iter=500,random_state=dataset.split_seed) if task=='classification' else Ridge(alpha=1.)
                    model=make_pipeline(StandardScaler(),core)
                elif model_family=='forest':
                    kind=RandomForestClassifier if task=='classification' else RandomForestRegressor
                    model=kind(n_estimators=trees,max_depth=6,n_jobs=1,random_state=dataset.split_seed)
                else:raise ValueError('unknown model:'+model_family)
                model.fit(dataset.x_train[rows],dataset.y_train[rows]);fits+=1
                predictions=[model.predict(x) for x in [dataset.x_validation,dataset.x_test]]
            scores=[]
            for truth,pred in zip([dataset.y_validation,dataset.y_test],predictions,strict=True):
                if task=='classification':score=accuracy_score(truth,pred)
                else:score=1/(1+mean_squared_error(truth,pred)/max(float(np.var(dataset.y_train)),1e-12))
                scores.append(float(score))
            key=','.join(sorted(subset));validation[key],test[key]=scores
    identity=f'{dataset.dataset_id}--{model_family}--{partition}--s{dataset.split_seed}'
    metadata=dict(game_id=identity,dataset_family=dataset.dataset_id,task=task,model=model_family,
                  partition=partition,split_seed=dataset.split_seed,owner_count=count,
                  model_fits=fits,utility_entries=len(validation),cold_build_seconds=time.perf_counter()-started,
                  train_indices=dataset.train_indices.tolist(),validation_indices=dataset.validation_indices.tolist(),
                  test_indices=dataset.test_indices.tolist(),owner_rows=owner_rows,
                  utility_definition='accuracy' if task=='classification' else '1/(1+MSE/train_target_variance)',
                  source_hash=dataset.dataset_hash)
    return FrozenOwnerGame(identity,owners,validation,test),metadata


def build_task_games(protocol: dict,root: Path,pilot: bool=False) -> tuple[dict,list]:
    games={};records=[]
    families=protocol['dataset_families'][:1] if pilot else protocol['dataset_families']
    for family in families:
        for seed in (protocol['split_seeds'][:1] if pilot else protocol['split_seeds']):
            dataset,task,source_hash=load_task(family,seed,protocol['maximum_rows'],root)
            for partition in protocol['owner_partitions']:
                for model in protocol['models']:
                    game,record=train_game(dataset,task,model,partition,protocol['owner_count'],protocol['forest_trees'])
                    record['raw_source_hash']=source_hash
                    games[game.dataset_id]=game;records.append(record)
    return games,records
