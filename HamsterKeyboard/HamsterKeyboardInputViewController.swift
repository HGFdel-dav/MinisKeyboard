//
//  KeyboardInputViewController.swift
//  HamsterKeyboard
//
//  Created by morse on 11/1/2023.
//

import HamsterKeyboardKit
import UIKit

public class HamsterKeyboardInputViewController: KeyboardInputViewController {
  public override func viewDidLoad() {
    MinisInkService.shared.registerFactory { MinisGoogleDigitalInkEngine() }
    super.viewDidLoad()
  }
}
