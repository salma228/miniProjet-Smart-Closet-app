import torch
import torch.nn as nn
from transformers import CLIPProcessor, CLIPModel
from PIL import Image
import os
import itertools
import random # Add this at the very top of outfit.py if it's not there

class CompatibilityMLP(nn.Module):
    def __init__(self, embedding_dim=512):
        super().__init__()
        self.fc1 = nn.Linear(embedding_dim * 2, 512)
        self.fc2 = nn.Linear(512, 128)
        self.fc3 = nn.Linear(128, 1)
        self.relu = nn.ReLU()
        self.sigmoid = nn.Sigmoid()
        
    def forward(self, item_a, item_b):
        x = torch.cat([item_a, item_b], dim=1)
        x = self.relu(self.fc1(x))
        x = self.relu(self.fc2(x))
        return self.sigmoid(self.fc3(x))

_clip_model = None
_clip_processor = None
_mlp_model = None
_embedding_cache = {}  # Stores embeddings so we don't compute the same image twice

def _load_models():
    global _clip_model, _clip_processor, _mlp_model
    if _clip_model is None:
        print("Loading FashionCLIP and MLP...")
        _clip_model = CLIPModel.from_pretrained("patrickjohncyh/fashion-clip")
        _clip_processor = CLIPProcessor.from_pretrained("patrickjohncyh/fashion-clip")
        
        BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        MLP_PATH = os.path.join(BASE, "models", "mlp_compatibility.pth")
        
        _mlp_model = CompatibilityMLP()
        _mlp_model.load_state_dict(torch.load(MLP_PATH, map_location='cpu'))
        _mlp_model.eval()

def get_embedding(image_path):
    global _embedding_cache
    _load_models()
    
    # Check cache first
    if image_path in _embedding_cache:
        return _embedding_cache[image_path]

    try:
        # database.py stores filenames, but images are inside data/user_images/
        full_path = image_path
        if not os.path.exists(full_path):
            BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            full_path = os.path.join(BASE, "data", "user_images", image_path)

        image = Image.open(full_path).convert("RGB")
        inputs = _clip_processor(images=image, return_tensors="pt")
        with torch.no_grad():
            out = _clip_model.get_image_features(**inputs)
            embs = out.image_embeds if hasattr(out, 'image_embeds') else out.pooler_output
            embs = embs / embs.norm(p=2, dim=-1, keepdim=True)
            emb = embs.squeeze(0)
            _embedding_cache[image_path] = emb
            return emb
    except Exception as e:
        print(f"Error processing {image_path}: {e}")
        return None

def score_compatibility(image_path_a, image_path_b):
    _load_models()
    emb_a = get_embedding(image_path_a)
    emb_b = get_embedding(image_path_b)
    
    if emb_a is None or emb_b is None:
        return 0.0
        
    with torch.no_grad():
        return _mlp_model(emb_a.unsqueeze(0), emb_b.unsqueeze(0)).item()


def rank_outfits(pools, top_n=3):
    """
    Takes the pools of clothes, scores every combination, and randomly samples 
    from the top 15 best unique outfits to allow for 'Try Another' variety.
    """
    _load_models()
    
    categories = list(pools.keys())
    if not categories:
        return []
        
    combinations = list(itertools.product(*pools.values()))
    scored_combos = []
    
    for combo_items in combinations:
        # Create a unique signature to detect duplicates
        img_sig = tuple(sorted(item.get("image_path", "") for item in combo_items))
        
        # Calculate the average compatibility score
        scores = []
        for i in range(len(combo_items)):
            for j in range(i + 1, len(combo_items)):
                path_a = combo_items[i].get("image_path")
                path_b = combo_items[j].get("image_path")
                if path_a and path_b:
                    scores.append(score_compatibility(path_a, path_b))
        
        avg_score = sum(scores) / len(scores) if scores else 0.0
        combo_dict = {categories[k]: combo_items[k] for k in range(len(categories))}
        scored_combos.append((combo_dict, avg_score, img_sig))
    
    # 1. Sort by score descending
    scored_combos.sort(key=lambda x: x[1], reverse=True)
    
    # 2. Filter out duplicates and collect the Top 15 unique outfits
    top_candidates = []
    seen_sigs = set()
    
    for combo_dict, score, img_sig in scored_combos:
        if img_sig in seen_sigs:
            continue
        seen_sigs.add(img_sig)
        top_candidates.append((combo_dict, score))
        
        # Stop once we have 15 excellent candidates
        if len(top_candidates) >= 15:
            break
            
    # 3. Randomly pick 'top_n' (e.g., 3) from those 15 candidates
    # If the wardrobe is tiny and has fewer than 15 options, just pick what we have
    num_to_pick = min(top_n, len(top_candidates))
    if num_to_pick == 0:
        return []
        
    selected = random.sample(top_candidates, num_to_pick)
    
    # 4. Format the results
    results = []
    for combo_dict, score in selected:
        if score >= 0.50:
            level = "Great"
        elif score >= 0.30:
            level = "Good"
        else:
            level = "Okay"
        results.append((combo_dict, level))
        
    # Sort the final 3 so the absolute best of the 3 is still first
    results.sort(key=lambda x: ("Great", "Good", "Okay").index(x[1]))
    
    return results